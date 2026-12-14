"""gRPC-Web bridge to the local ``iot_manager`` dynamic-light features.

Harmony writes the firmware effect over HID; ``iot_manager`` (the service that
ships with the official app, listening on ``127.0.0.1:6015``) streams the
matching screen / audio frames for the `Screen color` and `Music flow` slots.
This mirrors what the official web app does, so Harmony needs no screen or
audio capture of its own.

The protocol is small enough to speak without third-party packages:

  1. ``StartClientMonitoring`` (server-streaming) returns ``ClientInfo`` with a
     ``session_id``. The HTTP stream must stay open for the session to live.
  2. ``AddDeviceFilter`` registers the keyboard / dongle vendor collection.
  3. ``ControlFeature(MUSIC_RHYTHM|SCREEN_LIGHT, start)`` starts or stops the
     worker that feeds frames.
  4. ``ControlDeviceLight(devicePath, MUSIC|SCREEN|OTHER)`` points the frames at
     the device (``OTHER`` detaches it again).
"""
from __future__ import annotations

import os
import re
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Iterable

from .hidwin import ATTACK_SHARK_VID, HidDeviceInfo, enumerate_hid

ORIGIN = "https://qmk.top"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 6015

# iot_manager.FeatureType
FEATURE_MUSIC_RHYTHM = 0
FEATURE_SCREEN_LIGHT = 1
# iot_manager.DeviceLight
LIGHT_MUSIC = 0
LIGHT_SCREEN = 1
LIGHT_OTHER = 2

VENDOR_USAGE = 2
VENDOR_USAGE_PAGE = 0xFFFF
DONGLE_PIDS = frozenset({0x5052, 0x5006})
DYNAMIC_MODES = {
    "LightScreenColor": ("screen", FEATURE_SCREEN_LIGHT, LIGHT_SCREEN),
    "LightMusicFollow2": ("music", FEATURE_MUSIC_RHYTHM, LIGHT_MUSIC),
    "LightMusicFollow3": ("music", FEATURE_MUSIC_RHYTHM, LIGHT_MUSIC),
}
PER_MODE = {
    "screen": (FEATURE_SCREEN_LIGHT, LIGHT_SCREEN),
    "music": (FEATURE_MUSIC_RHYTHM, LIGHT_MUSIC),
}

# iot_manager.ServiceType: the worker services the manager launches.
SERVICE_RHYTHM = 0
SERVICE_SCREEN_CAPTURE = 1
SERVICE_SYSTEM_INFO = 2
SERVICE_KEYBOARD_MONITOR = 3
SERVICE_COMMON_HID = 4
SERVICE_NAMES = {
    SERVICE_RHYTHM: "rhythm_service",
    SERVICE_SCREEN_CAPTURE: "screen_capture_service",
    SERVICE_SYSTEM_INFO: "system_info_hid_rs",
    SERVICE_KEYBOARD_MONITOR: "keyboard_monitor_service",
    SERVICE_COMMON_HID: "common_hid_rs",
}
# Each worker listens on its own loopback port; iot_manager connects to it.
SERVICE_PORTS = {
    SERVICE_RHYTHM: 3839,
    SERVICE_SCREEN_CAPTURE: 3840,
    SERVICE_SYSTEM_INFO: 3850,
    SERVICE_KEYBOARD_MONITOR: 3834,
    SERVICE_COMMON_HID: 3838,
}
# Which worker each dynamic effect needs.
MODE_SERVICE = {"music": SERVICE_RHYTHM, "screen": SERVICE_SCREEN_CAPTURE}

MANAGER_EXE = "iot_manager_rs.exe"
MANAGER_PORT = DEFAULT_PORT
MANAGER_DIRS = (
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "iot_manager",
    Path(os.environ.get("APPDATA", "")) / "Attack Shark Driver v4" / "iot_manager",
)

_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)


class IotManagerError(RuntimeError):
    """Raised when the local iot_manager service cannot be reached."""


# ------------------------------------------------------------ protobuf helpers
def _varint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _field_int(number: int, value: int) -> bytes:
    return _varint(number << 3) + _varint(value)


def _field_bytes(number: int, raw: bytes) -> bytes:
    return _varint((number << 3) | 2) + _varint(len(raw)) + raw


def _field_str(number: int, value: str) -> bytes:
    return _field_bytes(number, value.encode("utf-8"))


def _read_varint(buf: bytes, offset: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = buf[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return value, offset


def parse_fields(message: bytes) -> list[tuple[int, bytes | int]]:
    """Return ``(field_number, value)`` pairs for one protobuf message."""
    fields: list[tuple[int, bytes | int]] = []
    offset = 0
    while offset < len(message):
        tag = message[offset]
        offset += 1
        number, wire = tag >> 3, tag & 7
        if wire == 0:
            value, offset = _read_varint(message, offset)
        elif wire == 2:
            length, offset = _read_varint(message, offset)
            value = message[offset:offset + length]
            offset += length
        elif wire == 5:
            value, offset = message[offset:offset + 4], offset + 4
        elif wire == 1:
            value, offset = message[offset:offset + 8], offset + 8
        else:  # pragma: no cover - malformed frame
            break
        fields.append((number, value))  # type: ignore[arg-type]
    return fields


def _canonical_path(path: str) -> str:
    r"""Normalise a HID interface path to the casing the official service uses.

    SetupAPI hands back lowercase paths (``\\?\hid#vid_3151&pid_5052&mi_02#...``)
    while ``iot_manager`` compares against ``\\?\HID#VID_3151&PID_5052&MI_02#...``
    and answers ``Device not found.`` for anything else.
    """
    parts = path.split("#")
    if len(parts) < 3:
        return path
    head = parts[0]
    if head.lower().startswith("\\\\?\\hid"):
        head = "\\\\?\\HID"
    return "#".join([head, parts[1].upper(), *parts[2:]])


def first_message(body: bytes) -> bytes:
    """Payload of the first length-prefixed gRPC-Web message in ``body``."""
    offset = 0
    while offset + 5 <= len(body):
        length = int.from_bytes(body[offset + 1:offset + 5], "big")
        chunk = body[offset + 5:offset + 5 + length]
        if len(chunk) < length:
            return b""
        if body[offset] == 0x00:
            return chunk
        offset += 5 + length
    return b""


def decode_chunked(body: bytes) -> bytes:
    """Undo HTTP transfer-encoding: chunked (best effort)."""
    out = bytearray()
    offset = 0
    while offset < len(body):
        line_end = body.find(b"\r\n", offset)
        if line_end == -1:
            break
        try:
            size = int(body[offset:line_end].strip(), 16)
        except ValueError:
            break
        offset = line_end + 2
        if size == 0:
            break
        out += body[offset:offset + size]
        offset += size + 2
    return bytes(out)


def parse_session(message: bytes) -> str:
    """Extract ``session_id`` from an ``iot_manager.ClientInfo`` message."""
    for number, value in parse_fields(message):
        if not isinstance(value, bytes):
            continue
        if number == 2:
            return value.decode("utf-8", "replace")
        if number == 1:
            nested = parse_session(value)
            if nested:
                return nested
    return ""


# ------------------------------------------------------- iot_manager services
def find_manager() -> Path | None:
    """Path to ``iot_manager_rs.exe`` if the official driver is installed."""
    for directory in MANAGER_DIRS:
        candidate = directory / MANAGER_EXE
        if candidate.is_file():
            return candidate
    return None


def port_open(port: int, host: str = DEFAULT_HOST, timeout: float = 0.15) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(timeout)
        return probe.connect_ex((host, port)) == 0


_SNAPSHOT_TTL = 2.0
_snapshot_cache: tuple[float, dict[str, Any]] | None = None


def services_snapshot(ttl: float = _SNAPSHOT_TTL) -> dict[str, Any]:
    """Which iot_manager worker services are listening right now.

    Cached briefly so a status poll does not probe six sockets every time.
    """
    global _snapshot_cache
    now = time.time()
    if _snapshot_cache is not None and now - _snapshot_cache[0] < ttl:
        return _snapshot_cache[1]
    services = {}
    for service, name in SERVICE_NAMES.items():
        port = SERVICE_PORTS[service]
        services[name] = {"port": port, "running": port_open(port)}
    snapshot = {
        "installed": find_manager() is not None,
        "manager": {"port": MANAGER_PORT, "running": port_open(MANAGER_PORT)},
        "services": services,
    }
    _snapshot_cache = (now, snapshot)
    return snapshot


def missing_services(snapshot: dict[str, Any] | None = None) -> list[str]:
    snapshot = snapshot or services_snapshot()
    return [name for name, info in snapshot["services"].items() if not info["running"]]


def _invalidate_snapshot() -> None:
    global _snapshot_cache
    _snapshot_cache = None


def _wait_port(port: int, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if port_open(port):
            return True
        time.sleep(0.2)
    return port_open(port)


def start_manager(wait: float = 8.0) -> bool:
    """Launch ``iot_manager_rs.exe`` when it is not running.

    The official app and the qmk.top page start it for you; Harmony does the
    same by itself (the Start Menu entry is just this exe in this folder) so the
    dynamic effects do not depend on either.
    """
    if port_open(MANAGER_PORT):
        return True
    exe = find_manager()
    if exe is None:
        return False
    flags = 0
    if hasattr(subprocess, "DETACHED_PROCESS"):
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        with open(os.devnull, "wb") as sink:
            subprocess.Popen([str(exe)], cwd=str(exe.parent), creationflags=flags,
                             stdin=sink, stdout=sink, stderr=sink, close_fds=True)
    except OSError:
        return False
    started = _wait_port(MANAGER_PORT, wait)
    if started:
        _invalidate_snapshot()
    return started


def _taskkill(image: str) -> None:
    taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
    try:
        subprocess.run([str(taskkill), "/F", "/IM", image],
                       capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        pass


def restart_manager(wait: float = 10.0) -> bool:
    """Replace a stale iot_manager and its workers, then start it again.

    A manager that stayed up while its workers died keeps answering gRPC but
    cannot bring them back ("Failed to connect to ...: transport error"); only a
    fresh process fixes that.
    """
    for name in SERVICE_NAMES.values():
        _taskkill(f"{name}.exe")
    _taskkill(MANAGER_EXE)
    time.sleep(0.8)
    return start_manager(wait)


# ------------------------------------------------------------------ transport
def _post_head(host: str, port: int, path: str, length: int,
               keep_alive: bool) -> bytes:
    headers = (
        f"POST {path} HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        "Content-Type: application/grpc-web+proto\r\n"
        "Accept: application/grpc-web+proto\r\n"
        "X-Grpc-Web: 1\r\n"
        f"Origin: {ORIGIN}\r\n"
        f"Content-Length: {length}\r\n"
    )
    if not keep_alive:
        headers += "Connection: close\r\n"
    return (headers + "\r\n").encode("ascii")


def _frame(payload: bytes) -> bytes:
    return b"\x00" + struct.pack(">I", len(payload)) + payload


class _MonitorStream:
    """A held-open server-streaming grpc-web call."""

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.sock = socket.create_connection((host, port), timeout=timeout)
        path = "/iot_manager.IotManager/StartClientMonitoring"
        self.sock.sendall(
            _post_head(host, port, path, 5, keep_alive=True) + b"\x00\x00\x00\x00\x00")
        head, rest = self._read_until(self.sock, b"\r\n\r\n")
        self.head = head.decode("latin-1", "replace")
        self._buf = bytearray(rest)
        self._lock = threading.Lock()
        self.ended = False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._drain, daemon=True)
        self._thread.start()

    @staticmethod
    def _read_until(sock: socket.socket, marker: bytes) -> tuple[bytes, bytes]:
        buf = b""
        while marker not in buf:
            part = sock.recv(4096)
            if not part:
                break
            buf += part
        before, _, after = buf.partition(marker)
        return before, after

    def _drain(self) -> None:
        while not self._stop.is_set():
            try:
                part = self.sock.recv(4096)
            except OSError:
                break
            if not part:
                break
            with self._lock:
                self._buf += part
        self.ended = True

    def snapshot(self) -> bytes:
        with self._lock:
            return bytes(self._buf)

    def wait_message(self, timeout: float) -> bytes:
        deadline = time.time() + timeout
        while time.time() < deadline:
            raw = self.snapshot()
            message = first_message(decode_chunked(raw)) or first_message(raw)
            if message:
                return message
            if self.ended:
                break
            time.sleep(0.05)
        raw = self.snapshot()
        return first_message(decode_chunked(raw)) or first_message(raw)

    def close(self) -> None:
        self._stop.set()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


class Reply:
    def __init__(self, head: bytes, body: bytes) -> None:
        raw_text = head.decode("latin-1", "replace") + body.decode("latin-1", "replace")
        match = re.search(r"grpc-status:\s*(\d+)", raw_text)
        self.grpc_status = match.group(1) if match else ""
        payload = first_message(decode_chunked(body)) or first_message(body)
        self.payload = payload
        self.message = ""
        for number, value in parse_fields(payload):
            if number == 2 and isinstance(value, bytes):
                self.message = value.decode("utf-8", "replace")
                break
        else:
            # Fallback for replies that do not carry a field-2 string.
            raw = "".join(chr(byte) for byte in payload if 32 <= byte < 127)
            if raw[:1] == "\x12":      # field 2 (message) with no success bit
                raw = raw[1:]
            self.message = raw
        self.body = body

    @property
    def success(self) -> bool:
        fields = parse_fields(self.payload)
        for number, value in fields:
            if number == 1 and not isinstance(value, bytes):
                return value == 1
        if self.message:
            return False
        return self.grpc_status in ("", "0")


# ------------------------------------------------------------------- the bridge
class IotManager:
    """Thread-safe client for the local ``iot_manager`` service."""

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                 timeout: float = 4.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._lock = threading.RLock()
        self._monitor: _MonitorStream | None = None
        self._session = ""
        self._active: str | None = None
        self._last_error = ""
        self._targets: list[tuple[str, int]] = []
        self._targets_at = 0.0
        self._attached: list[tuple[str, int]] = []
        self._feature = FEATURE_MUSIC_RHYTHM
        self._light = LIGHT_MUSIC
        self._watchdog: threading.Thread | None = None
        self._watch_stop: threading.Event | None = None

    # ---------------------------------------------------------------- status
    @property
    def active(self) -> str | None:
        return self._active

    def status(self) -> dict[str, Any]:
        return {
            # The monitoring HTTP stream can end while the frame worker keeps
            # running; the attached state is what matters for the UI.
            "available": bool(self._active or (self._session and self._monitor
                                               and not self._monitor.ended)),
            "active": self._active,
            "error": self._last_error,
        }

    # --------------------------------------------------------------- helpers
    def _rpc(self, method: str, payload: bytes) -> Reply:
        body = _frame(payload)
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError as exc:
            raise IotManagerError(
                f"iot_manager is not running on {self.host}:{self.port}") from exc
        try:
            sock.sendall(_post_head(self.host, self.port,
                                    f"/iot_manager.IotManager/{method}", len(body),
                                    keep_alive=False) + body)
            raw = b""
            while True:
                part = sock.recv(4096)
                if not part:
                    break
                raw += part
        finally:
            sock.close()
        head, _, rest = raw.partition(b"\r\n\r\n")
        return Reply(head, rest)

    def _ensure_session(self) -> str:
        if self._session and self._monitor and not self._monitor.ended:
            return self._session
        self._close_monitor()
        try:
            monitor = _MonitorStream(self.host, self.port, self.timeout)
        except OSError as exc:
            raise IotManagerError(
                f"iot_manager is not running on {self.host}:{self.port}") from exc
        message = monitor.wait_message(3.0)
        session = parse_session(message)
        if not session:
            session = self._uuid_from(monitor.snapshot())
        if not session:
            monitor.close()
            raise IotManagerError(
                "iot_manager is running but did not open a session "
                "(close the official app or a qmk.top tab and retry)")
        self._monitor = monitor
        self._session = session
        return session

    @staticmethod
    def _uuid_from(raw: bytes) -> str:
        match = _UUID_RE.search(raw.decode("latin-1", "replace"))
        return match.group(0) if match else ""

    def _close_monitor(self) -> None:
        if self._monitor is not None:
            try:
                self._monitor.close()
            except Exception:  # noqa: BLE001
                pass
        self._monitor = None
        self._session = ""

    def _device_targets(self, info: HidDeviceInfo | None = None) -> list[tuple[str, int]]:
        if info is not None and info.usage_page == VENDOR_USAGE_PAGE \
                and info.usage == VENDOR_USAGE:
            return [(info.path, info.pid)]
        if self._targets and time.time() - self._targets_at < 5.0:
            return self._targets
        found: list[tuple[str, int]] = []
        seen: set[str] = set()
        try:
            for device in enumerate_hid():
                if device.vid != ATTACK_SHARK_VID:
                    continue
                if device.usage_page != VENDOR_USAGE_PAGE or device.usage != VENDOR_USAGE:
                    continue
                key = device.path.lower()
                if key in seen:
                    continue
                seen.add(key)
                found.append((device.path, device.pid))
        except OSError as exc:  # pragma: no cover - enumeration failure
            raise IotManagerError(f"Could not enumerate HID devices: {exc}") from exc
        # The official app attaches to the MI_02 vendor lighting collection;
        # a 2.4G dongle can expose more than one, so keep that one first.
        found.sort(key=lambda item: 0 if "&MI_02" in item[0].upper() else 1)
        self._targets = found
        self._targets_at = time.time()
        return found

    @staticmethod
    def _device_type(pid: int) -> int:
        return 1 if pid in DONGLE_PIDS else 0    # 0 = keyboard, 1 = dongle

    @staticmethod
    def _primary(targets: list[tuple[str, int]]) -> tuple[str, int] | None:
        """Attach the stream to one transport only.

        Both the wired keyboard and the 2.4G dongle can enumerate at once, and
        a second ``ControlDeviceLight`` call moves the stream away from the one
        the keyboard is actually using (the sync slot then times out after a
        second). Prefer the wired path.
        """
        for path, pid in targets:
            if pid not in DONGLE_PIDS:
                return path, pid
        return targets[0] if targets else None

    def _add_filter(self, session: str, pid: int) -> None:
        payload = _field_str(1, session) + _field_bytes(2, (
            _field_int(1, self._device_type(pid))
            + _field_int(2, ATTACK_SHARK_VID)
            + _field_int(3, pid)
            + _field_int(4, VENDOR_USAGE)
            + _field_int(5, VENDOR_USAGE_PAGE)
            + _field_int(6, 2)
        ))
        self._rpc("AddDeviceFilter", payload)

    def _control_feature(self, session: str, feature: int, start: bool) -> Reply:
        payload = (_field_int(1, feature) + _field_int(2, 1 if start else 0)
                   + _field_str(3, session))
        return self._rpc("ControlFeature", payload)

    def _control_light(self, session: str, path: str, light: int) -> Reply:
        payload = _field_str(1, path) + _field_int(2, light) + _field_str(4, session)
        return self._rpc("ControlDeviceLight", payload)

    def _control_service(self, session: str, service: int | None = None,
                         start: bool = True, process_id: int | None = None) -> Reply:
        payload = b""
        if service is not None:
            payload += _field_int(1, service)
        payload += _field_int(2, 1 if start else 0)
        if process_id is not None:
            payload += _field_int(3, process_id)
        payload += _field_str(4, session)
        return self._rpc("ControlService", payload)

    def ensure_service(self, service: int, force: bool = False) -> bool:
        """Make sure an iot_manager worker (rhythm / screen capture) is up.

        iot_manager usually launches its workers itself, but when one is missing
        every ``ControlFeature`` fails with "Failed to connect to ...: transport
        error". Harmony starts the manager if it is down, asks it to start the
        worker through the official ``ControlService`` RPC and, when the manager
        is stale, restarts it once and retries. It never starts a worker whose
        port is already listening, so nothing is duplicated.
        """
        port = SERVICE_PORTS.get(service)
        if port is None:
            return False
        if not force and port_open(port):
            return True
        with self._lock:
            if not force and port_open(port):
                return True
            name = SERVICE_NAMES.get(service, f"service {service}")
            if not port_open(MANAGER_PORT) and not start_manager():
                self._last_error = ("iot_manager is not installed or could not be started; "
                                    "install the official driver once")
                return False
            if self._start_worker(service, port):
                return True
            # The manager answered but the worker never came up: it is stale.
            self._close_monitor()
            if restart_manager() and self._start_worker(service, port):
                return True
            self._last_error = f"{name} did not start on port {port}"
            return False

    def _start_worker(self, service: int, port: int) -> bool:
        try:
            session = self._ensure_session()
        except IotManagerError as exc:
            self._last_error = str(exc)
            return False
        reply = self._control_service(session, service=service, start=True)
        if not reply.success:
            name = SERVICE_NAMES.get(service, f"service {service}")
            self._last_error = reply.message or f"Could not start {name}"
        started = _wait_port(port, 6.0)
        if started:
            _invalidate_snapshot()
        return started

    def repair(self) -> dict[str, Any]:
        """Start iot_manager and the workers the dynamic effects need."""
        start_manager()
        for service in (SERVICE_COMMON_HID, SERVICE_RHYTHM, SERVICE_SCREEN_CAPTURE):
            self.ensure_service(service)
        state = self.status()
        state["services"] = services_snapshot(ttl=0)
        return {"ok": bool(state["services"]["manager"]["running"]), "iotManager": state}

    def _attach(self, session: str, path: str, light: int) -> tuple[Reply, str]:
        """Attach one device, trying the canonical path casing first."""
        canonical = _canonical_path(path)
        candidates = [canonical] if canonical == path else [canonical, path]
        reply = self._control_light(session, candidates[0], light)
        for candidate in candidates[1:]:
            if reply.success:
                break
            reply = self._control_light(session, candidate, light)
        return reply, canonical

    # ------------------------------------------------------------------ api
    def start(self, mode: str, info: HidDeviceInfo | None = None) -> dict[str, Any]:
        """Attach the iot_manager stream for ``mode`` ('screen' or 'music')."""
        with self._lock:
            if mode not in PER_MODE:
                raise ValueError("Unknown dynamic light mode")
            feature, light = PER_MODE[mode]
            other = FEATURE_MUSIC_RHYTHM if feature == FEATURE_SCREEN_LIGHT \
                else FEATURE_SCREEN_LIGHT
            self._last_error = ""
            try:
                session = self._ensure_session()
                # Start the worker this effect needs (rhythm / screen capture)
                # before asking for the feature, otherwise iot_manager answers
                # "Failed to connect to ...: transport error".
                self.ensure_service(MODE_SERVICE.get(mode, -1))
                targets = self._device_targets(info)
                primary = self._primary(targets)
                if primary is None:
                    raise IotManagerError("Keyboard not found for iot_manager")
                self._targets = targets
                self._targets_at = time.time()
                for _, pid in targets:
                    self._add_filter(session, pid)
                self._control_feature(session, other, False)
                # The official app ignores the ControlFeature result and always
                # attaches the device, so a failure here must not abort the
                # feature. It is still worth surfacing: iot_manager reports
                # "Failed to connect to Rhythm / ScreenCapture: transport error"
                # when its worker service is not running.
                started = self._control_feature(session, feature, True)
                if not started.success:
                    self._last_error = started.message or "Could not start the feature"
                # The worker needs a moment before it owns the device path.
                time.sleep(0.2)
                attached, used_path = self._attach(session, primary[0], light)
                if not attached.success:
                    time.sleep(0.4)
                    attached, used_path = self._attach(session, primary[0], light)
                if not attached.success:
                    raise IotManagerError(
                        attached.message or "iot_manager did not accept the device path")
                self._attached = [(used_path, primary[1])]
                self._feature = feature
                self._light = light
                self._active = mode
                self._start_watchdog()
            except IotManagerError as exc:
                self._last_error = str(exc)
                self._active = None
                raise
            return self.status()

    def _start_watchdog(self) -> None:
        """Keep the attachment alive the way the official page does.

        iot_manager closes the monitoring stream now and then, and a busy 2.4G
        link can drop the device path. A cheap re-attach every few seconds keeps
        Music flow / Screen color running without user action.
        """
        self._stop_watchdog()
        stop = threading.Event()
        self._watch_stop = stop
        self._watchdog = threading.Thread(target=self._watch, args=(stop,), daemon=True)
        self._watchdog.start()

    def _stop_watchdog(self) -> None:
        if self._watch_stop is not None:
            self._watch_stop.set()
            self._watch_stop = None
        self._watchdog = None

    def _watch(self, stop: threading.Event) -> None:
        delay = 1.5
        while not stop.wait(delay):
            delay = 4.0
            with self._lock:
                if stop.is_set() or not self._active:
                    return
                try:
                    # Keep the worker this effect needs alive; if it died,
                    # ask iot_manager to start it again before re-attaching.
                    service = MODE_SERVICE.get(self._active or "")
                    if service is not None and not port_open(SERVICE_PORTS[service]):
                        self._control_service(self._ensure_session(),
                                              service=service, start=True)
                    if self._monitor is None or self._monitor.ended:
                        session = self._ensure_session()
                        pids = {pid for _, pid in (self._targets or self._attached)}
                        for pid in pids:
                            self._add_filter(session, pid)
                        self._control_feature(session, self._feature, True)
                    for path, _ in self._attached:
                        self._control_light(self._session, path, self._light)
                except IotManagerError as exc:
                    self._last_error = str(exc)
                    if "not running" in str(exc).lower():
                        self._active = None
                        return

    def suspend(self) -> dict[str, Any]:
        """Stop the frames but keep the session stream for a quick re-attach.

        Used around HID writes: closing the whole session on every slider tick
        makes iot_manager reconnect constantly.
        """
        with self._lock:
            self._stop_watchdog()
            if not self._session:
                self._active = None
                return self.status()
            try:
                self._control_feature(self._session, FEATURE_MUSIC_RHYTHM, False)
                self._control_feature(self._session, FEATURE_SCREEN_LIGHT, False)
                for path, _ in self._attached:
                    self._control_light(self._session, path, LIGHT_OTHER)
            except IotManagerError as exc:
                self._last_error = str(exc)
                self._close_monitor()
            finally:
                self._active = None
                self._attached = []
            return self.status()

    def stop(self) -> dict[str, Any]:
        """Detach the stream and restore normal lighting."""
        with self._lock:
            self._stop_watchdog()
            if not self._session:
                self._active = None
                return self.status()
            try:
                self._control_feature(self._session, FEATURE_MUSIC_RHYTHM, False)
                self._control_feature(self._session, FEATURE_SCREEN_LIGHT, False)
                for path, _ in self._attached or self._fallback_targets():
                    self._control_light(self._session, path, LIGHT_OTHER)
            except IotManagerError as exc:  # service died: nothing to release
                self._last_error = str(exc)
            finally:
                self._close_monitor()
                self._active = None
                self._attached = []
            return self.status()

    def _fallback_targets(self) -> Iterable[tuple[str, int]]:
        try:
            return self._device_targets()
        except IotManagerError:
            return []