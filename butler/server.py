"""Local web server for Harmony — a lightweight X820 Ultra configurator."""
from __future__ import annotations

import argparse
import base64
import http.client
import json
import mimetypes
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__
from .core import (Keyboard, HidError, LIGHT_LABELS, LIGHT_MODES,
                   MACRO_BYTES, MACRO_SLOTS, REPORT_RATES, SIDE_LIGHT_INDEX, SIDE_LIGHT_MODES,
                   SYSTEMS, find_keyboard)
from .dynamics import EffectsEngine, EffectsUnavailable

if getattr(sys, "frozen", False):
    # PyInstaller onedir/onefile: bundled data lives in _MEIPASS (the
    # _internal directory for onedir builds).
    ROOT = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
else:
    ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"

VERSION = __version__

# --------------------------------------------------------------- Windows startup
# Per-user Run key: the entry shows up in Task Manager → Startup apps as
# "Harmony", and deleting the value is what removes it from that list again.
STARTUP_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_NAME = "Harmony"


def startup_command() -> str:
    """The command Windows runs at logon.

    Harmony is a local server that also keeps the dynamic effects streaming, so it
    starts without a browser window: the keyboard keeps animating and launching
    Harmony again only brings the existing window back.
    """
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --no-browser'
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    launcher = str(pythonw) if pythonw.is_file() else str(python)
    return f'"{launcher}" "{ROOT / "run.py"}" --no-browser'


def startup_state() -> dict:
    import winreg
    command = startup_command()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_KEY) as key:
            current, _ = winreg.QueryValueEx(key, STARTUP_NAME)
    except FileNotFoundError:
        return {"enabled": False, "command": command, "current": None, "stale": False}
    except OSError as exc:
        return {"enabled": False, "command": command, "current": None,
                "stale": False, "error": str(exc)}
    current = str(current)
    return {"enabled": True, "command": command, "current": current,
            "stale": current != command}


def set_startup(enabled: bool) -> dict:
    import winreg
    if enabled:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, STARTUP_KEY, 0,
                                winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, STARTUP_NAME, 0, winreg.REG_SZ, startup_command())
    else:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_KEY, 0,
                                winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, STARTUP_NAME)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise ValueError(f"Could not remove the startup entry: {exc}") from exc
    return startup_state()


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


LAYOUT = _read_json(WEB / "layout_ak820.json", {"width": 773, "height": 299, "keys": []})
KEYMAP = _read_json(ROOT / "data/keymap.json", [])
BY_HID = {}
for _e in KEYMAP:
    _h = _e.get("hidCode")
    if isinstance(_h, int) and _h not in BY_HID:
        BY_HID[_h] = _e
BY_SLOT = {}
for _k in LAYOUT.get("keys", []):
    if _k.get("index") is not None:
        BY_SLOT[_k["index"]] = _k

COMBO_NAMES = {0xE0: "Ctrl", 0xE1: "Shift", 0xE2: "Alt", 0xE3: "Win",
               0xE4: "Ctrl", 0xE5: "Shift", 0xE6: "Alt", 0xE7: "Win"}

# Light modes that stay idle unless a frame stream is running. Harmony produces
# that stream itself (butler/dynamics.py); see docs/PROTOCOL.md §4.13.
DYNAMIC_MODES = {
    "LightScreenColor": "screen",
    "LightMusicFollow2": "music",
    "LightMusicFollow3": "music",
}


def key_label(hid: int) -> str:
    if hid == 0:
        return "Disabled"
    if hid <= 0xFF and hid in BY_HID:
        return BY_HID[hid]["value"]
    if hid > 0xFFFF:
        # Find the first entry with that exact composite code.
        for e in KEYMAP:
            if e.get("hidCode") == hid:
                return e["value"]
    return f"0x{hid:X}"


def decode_group(group: bytes) -> dict:
    g = list(group)
    if g == [0, 0, 0, 0]:
        return {"type": "disabled", "label": "Disabled"}
    if g[0] == 0 and g[1] == 0 and g[3] == 0:
        return {"type": "key", "hid": g[2], "label": key_label(g[2])}
    if g[0] == 9:
        mode_names = {0: "Repeat", 1: "Toggle", 2: "Hold"}
        mode_label = mode_names.get(g[1], "Repeat")
        return {
            "type": "macro",
            "label": f"Macro {g[2] + 1} · {mode_label}",
            "macroIndex": g[2],
            "macroMode": g[1],
        }
    if g[0] == 10:
        if g[1] == 1 and g[2] == 0:
            return {"type": "fn", "label": "Fn"}
        return {"type": "function", "label": "Special function"}
    if g[0] == 1:
        return {"type": "mouse", "label": "Mouse button"}
    if g[0] == 0:
        mods = []
        if g[1] in COMBO_NAMES:
            mods.append(COMBO_NAMES[g[1]])
        main = key_label(g[2])
        if g[3]:
            mods.append(key_label(g[3]))
        return {"type": "combo", "label": " + ".join(mods + [main])}
    # Vendor "function" groups (0x03, 0x06, 0x08, 0x13, ...) pack the code
    # into the four bytes, the same way matrixToHid does.
    packed = (g[0] << 24) | (g[1] << 16) | (g[2] << 8) | g[3]
    label = key_label(packed)
    if not label.startswith("0x"):
        return {"type": "function", "hid": packed, "label": label}
    return {"type": "function", "label": f"Function 0x{g[0]:02X}"}


class DeviceManager:
    """Direct HID to the keyboard, over the cable or the 2.4G dongle.

    There is no service in between: :func:`butler.core.find_keyboard` locates the
    vendor lighting collection (interface ``MI_02``) for both the wired PIDs and
    the receiver's, and :class:`butler.core.Keyboard` speaks the protocol over
    ``hid.dll``. When the collection is not there yet (keyboard asleep, dongle
    re-pairing) the manager rescans for a few seconds before giving up.
    """

    RESCAN_SECONDS = 4.0

    def __init__(self):
        self.lock = threading.RLock()
        self.kb: Keyboard | None = None
        self.last_error: str | None = None
        self.last_status: dict | None = None
        self.transport = "auto"     # auto | direct
        self.route = "direct"
        # Last colour the user chose per light ("light"/"sideLight"). Some
        # firmware modes (User picture) store a fixed placeholder in the 0x87
        # colour bytes, so the read alone cannot always remember the real one.
        self.last_colors: dict[str, int] = {}

    def close(self):
        with self.lock:
            if self.kb is not None:
                try:
                    self.kb.close()
                except Exception:  # noqa: BLE001
                    pass
                self.kb = None

    def _connect(self) -> Keyboard:
        self.close()
        self.kb = self._open_keyboard()
        self.last_error = None
        return self.kb

    def reconnect(self) -> Keyboard | None:
        """Reopen the device after a transport error.

        Called by the effect engine when a frame write fails (the handle dies
        when the keyboard is unplugged or the cable is swapped for the dongle).
        Returns the new handle, or ``None`` when the keyboard is not there.
        """
        # A frame worker must not wait for an HTTP operation that is stopping
        # and joining that very worker while holding this lock. Retry later.
        if not self.lock.acquire(blocking=False):
            return None
        try:
            try:
                return self._connect()
            except Exception:  # noqa: BLE001 - the device is simply absent
                self.close()
                return None
        finally:
            self.lock.release()

    def _open_keyboard(self) -> Keyboard:
        # ``auto`` keeps looking for a few seconds so a dongle that is still
        # pairing (or a keyboard just plugged in) is picked up without a manual
        # retry; ``direct`` fails on the first pass for a fast error.
        deadline = time.monotonic() + (self.RESCAN_SECONDS if self.transport == "auto" else 0.0)
        while True:
            info = find_keyboard()
            if info is not None:
                self.route = "direct"
                return Keyboard(info=info)
            if time.monotonic() >= deadline:
                break
            time.sleep(0.4)
        raise HidError("Keyboard not found over USB or the 2.4G dongle. Connect it, "
                       "press a key to wake the receiver and try again.")

    def connection(self) -> dict:
        kb = self.kb
        link = "unknown" if kb is None else (
            "wireless" if getattr(kb, "dongle", False) else "wired")
        return {"mode": self.transport, "route": self.route, "link": link}

    def set_transport(self, mode: str) -> dict:
        if mode not in ("auto", "direct"):
            raise ValueError("Invalid connection mode")
        with self.lock:
            self.transport = mode
            self.close()
            self.last_status = None
        return self.connection()

    def call(self, fn, *, write=False):
        with self.lock:
            # A streaming effect owns the interface: the firmware does not answer
            # reads (and a write would be interleaved into the frame stream), so
            # pause it around every exchange and re-attach afterwards. When the
            # caller already paused it (dynamic_light) leave it alone.
            resumed = None if EFFECTS.suspended else EFFECTS.active
            if resumed:
                try:
                    EFFECTS.suspend()
                except EffectsUnavailable:
                    resumed = None
            info = None
            try:
                kb = self.kb or self._connect()
                info = getattr(kb, "info", None)
                try:
                    return fn(kb)
                except (HidError, OSError) as exc:
                    self.last_error = str(exc)
                    if write:
                        self.close()
                        raise HidError(
                            f"Could not confirm the write ({exc}); it may already "
                            f"have been applied. Reconnect and read the "
                            f"configuration before trying again.") from exc
                    # One reconnect attempt for stale handles / replugged devices.
                    try:
                        kb = self._connect()
                        info = getattr(kb, "info", None)
                        return fn(kb)
                    except Exception as exc2:  # noqa: BLE001
                        self.last_error = str(exc2)
                        self.close()
                        raise
            finally:
                if resumed:
                    try:
                        time.sleep(0.25)
                        EFFECTS.start(resumed, info)
                    except EffectsUnavailable as exc:
                        _log_effects_error(exc)

    def status(self, io: bool = True) -> dict:
        if not io and self.last_status is not None:
            return self.last_status
        try:
            status = self.call(lambda kb: kb.status())
        except Exception as exc:  # noqa: BLE001
            return {"connected": False, "error": str(exc), "route": self.route}
        status["route"] = self.route
        self.last_status = status
        for key in ("light", "sideLight"):
            value = _real_color(status.get(key))
            if value is not None:
                self.last_colors[key] = value
        # A restart (or a replug) must not leave a sync effect frozen: the
        # keyboard keeps "Music flow" / "Screen color" selected, but the frame
        # stream lives in Harmony, so adopt it again without a click.
        _adopt_dynamic_effect(status)
        return status


DEV = DeviceManager()

# One dynamic effect at a time, streamed straight to the keyboard. Harmony
# captures the screen and the audio itself (butler/capture.py); nothing is
# delegated to the official driver's services.
EFFECTS = EffectsEngine(lambda: getattr(DEV, "kb", None), reconnect=DEV.reconnect)


def _dynamic_hint() -> dict:
    """State of the frame stream, as returned by ``/api/effects``."""
    try:
        state = EFFECTS.status()
    except Exception as exc:  # noqa: BLE001
        state = {"enabled": EFFECTS.enabled, "available": False,
                 "mode": None, "error": str(exc)}
    state["active"] = state.get("mode")
    return state


def _log_effects_error(exc: Exception) -> None:
    """Keep the reason visible in the console that runs Harmony."""
    if sys.stderr is not None:
        sys.stderr.write(f"[dynamic] {exc}\n")
        sys.stderr.flush()


class dynamic_light:
    """Pause the frame stream while a HID write is in flight.

    ``requested`` is the effect being written now (if it is one of the sync
    slots). ``resume`` restarts whatever was running before the write, which is
    what side-light or colour edits need while Screen color / Music flow stays
    selected; picking a static effect passes neither and leaves the stream off.
    """

    def __init__(self, requested: str | None = None, resume: bool = False) -> None:
        self.requested = requested
        self.resume = resume
        self.previous = None

    def __enter__(self):
        # Serialize the whole change with background adoption, not just the
        # individual HID call. Otherwise it could restart the old sync slot
        # between stopping the stream and writing a user's static selection.
        DEV.lock.acquire()
        try:
            self.previous = EFFECTS.active
            if EFFECTS.active:
                try:
                    if self.requested or self.resume:
                        EFFECTS.suspend()
                    else:
                        EFFECTS.stop()
                except EffectsUnavailable as exc:
                    _log_effects_error(exc)
        except BaseException:
            DEV.lock.release()
            raise
        return self

    def __exit__(self, *exc_info):
        try:
            mode = self.requested if self.requested else (
                self.previous if self.resume and not exc_info[0] else None)
            if mode:
                # The firmware needs a moment between the 0x07 LED-mode write
                # and the first frame; do not reapply the lighting configuration.
                time.sleep(0.25)
                kb = getattr(DEV, "kb", None)
                info = getattr(kb, "info", None)
                try:
                    EFFECTS.start(mode, info)
                except EffectsUnavailable as exc:
                    _log_effects_error(exc)
        finally:
            DEV.lock.release()
        return False


def dynamic_mode_for(mode: str) -> str | None:
    return DYNAMIC_MODES.get(mode)


def _dynamic_selection(section: dict | None) -> tuple[str | None, int]:
    """Use the main-key source only: this model has no side-strip sync slots."""
    if not isinstance(section, dict):
        return None, 2
    source = dynamic_mode_for(section.get("mode", ""))
    if source is None:
        return None, 2
    try:
        speed = max(0, min(4, int(section.get("speed", 2))))
    except (TypeError, ValueError):
        speed = 2
    return source, speed


# A dynamic effect survives a Harmony restart: the keyboard keeps the slot
# selected, but the frames were streamed by the previous process, so the keys
# sit on a frozen frame until the effect is picked again. Adoption is retried,
# but not on every status read (opening the audio loopback is not free).
ADOPT_RETRY_SECONDS = 30.0
_adopt_retry_at: dict[str, float] = {}


def _adopt_dynamic_effect(status: dict | None) -> str | None:
    """Resume Screen color / Music flow when the keyboard still has it on.

    Returns the mode that was started, or ``None`` when there was nothing to
    adopt. The speed comes from the keyboard itself; the sensitivity stays at
    the engine's value and is re-applied by the UI when it opens.
    """
    if not isinstance(status, dict) or not status.get("connected"):
        return None
    if EFFECTS.active:
        return None
    mode, speed = _dynamic_selection(status.get("light"))
    if mode is None:
        return None
    now = time.monotonic()
    if _adopt_retry_at.get(mode, 0.0) > now:
        return None
    # Starting the stream while a read is in flight would interleave frames
    # with the report, so it happens under the same lock as DeviceManager.call.
    with DEV.lock:
        if EFFECTS.active:
            return None
        EFFECTS.set_speed(speed)
        keyboard = getattr(DEV, "kb", None)
        try:
            EFFECTS.start(mode, getattr(keyboard, "info", None))
        except EffectsUnavailable as exc:
            _adopt_retry_at[mode] = now + ADOPT_RETRY_SECONDS
            _log_effects_error(exc)
            return None
    _adopt_retry_at.pop(mode, None)
    if sys.stderr is not None:
        sys.stderr.write(f"[effects] resumed {mode} from the keyboard state\n")
        sys.stderr.flush()
    return mode


def _warm_up() -> dict | None:
    """Read/adopt the saved effect; callers may retry when devices appear."""
    try:
        return DEV.status()
    except Exception:  # noqa: BLE001 - no keyboard yet; retry in the supervisor
        return None


def _recover_effects(stop: threading.Event) -> None:
    """Retry startup and dead workers without relying on a browser/status poll.

    Healthy streams recover capture/HID failures in their own worker. This
    supervisor handles a keyboard/audio endpoint absent at logon, or an
    unexpectedly exited worker. It never rewrites the lighting configuration.
    """
    startup = True
    while not stop.is_set():
        try:
            if EFFECTS.active:
                startup = False
            elif (EFFECTS.enabled and (startup or EFFECTS.status().get("recovering"))):
                with DEV.lock:
                    # A user may have picked an effect while this thread waited.
                    if not stop.is_set() and not EFFECTS.active:
                        status = _warm_up() or {}
                        if EFFECTS.active:
                            startup = False
                        elif (status.get("connected")
                              and isinstance(status.get("light"), dict)
                              and not dynamic_mode_for(status["light"].get("mode", ""))):
                            startup = False
                            EFFECTS.stop()   # a static selection cancels recovery
        except Exception as exc:  # noqa: BLE001 - sources may appear after logon
            _log_effects_error(exc)
        if stop.wait(5.0):
            break


def _light_from_body(mode: str, body: dict, rgb: int) -> dict:
    """Describe the effect we just wrote.

    The firmware does not answer the 0x87 light read while a sync slot
    (Screen color / Music flow) is selected, so the verification read is skipped
    for those and the values we sent are reported back instead.
    """
    idx = LIGHT_MODES.index(mode) if mode in LIGHT_MODES else 0
    return {
        "mode": mode,
        "label": LIGHT_LABELS.get(mode, mode),
        "modeIndex": idx,
        "brightness": max(0, min(4, int(body.get("brightness", 4)))),
        "speed": max(0, min(4, int(body.get("speed", 2)))),
        "option": max(0, min(15, int(body.get("option", 0)))),
        "rgb": rgb,
        "dazzle": bool(body.get("dazzle", False)),
        "raw": "",
    }


def _side_light_from_body(mode: str, body: dict, rgb: int) -> dict:
    """Side-strip twin of :func:`_light_from_body`, using firmware mode IDs."""
    idx = SIDE_LIGHT_INDEX.get(mode, 0)
    return {
        "mode": mode,
        "supported": mode in SIDE_LIGHT_MODES,
        "label": LIGHT_LABELS.get(mode, mode),
        "modeIndex": idx,
        "brightness": max(0, min(4, int(body.get("brightness", 4)))),
        "speed": max(0, min(4, int(body.get("speed", 2)))),
        "option": max(0, min(15, int(body.get("option", 0)))),
        "rgb": rgb,
        "dazzle": bool(body.get("dazzle", False)),
        "raw": "",
    }


# The firmware's 384-byte colour map sits one matrix column (6 slots) ahead of
# the key matrix for the top row: painting slot 18 lights the key reported at
# slot 12 (F2), and slot 78 lights F12. Measured on hardware; the rest of the
# board maps 1:1. The editor works in layout slots, so reads and writes are
# translated around it.
TOP_ROW_STEP = 6


def _colour_slot(index: int) -> int:
    """Colour-map position for a layout slot (top row of each column shifted)."""
    if index and index % TOP_ROW_STEP == 0 and index <= 90:
        return index + TOP_ROW_STEP
    return index


def _colour_map(colors: bytes, to_layout: bool) -> bytes:
    """Translate the colour map between device and layout slot order."""
    out = bytearray(colors)
    for key in LAYOUT.get("keys", []):
        index = key.get("index")
        if not isinstance(index, int):
            continue
        device = _colour_slot(index)
        if device == index:
            continue
        if device * 3 + 3 > len(out) or index * 3 + 3 > len(out):
            continue
        if to_layout:
            out[index * 3:index * 3 + 3] = colors[device * 3:device * 3 + 3]
        else:
            out[device * 3:device * 3 + 3] = colors[index * 3:index * 3 + 3]
    return bytes(out)


def _read_after_write(fn):
    last: Exception | None = None
    for attempt in range(3):
        try:
            result = DEV.call(fn)
            if result is not None:
                return result
        except (HidError, OSError) as exc:
            last = exc
        time.sleep(0.12 if attempt == 0 else 0.25)
    raise HidError("The write was sent but could not be verified. "
                   "Reconnect and read the configuration before trying again.") from last


# Modes whose 0x87/0x88 colour bytes are a placeholder instead of the colour
# the user picked. Harmony forces (0, 200, 200) for User picture in the packet.
PLACEHOLDER_COLOR_MODES = frozenset({"LightUserPicture"})


def _real_color(section: dict | None) -> int | None:
    """Colour reported by a light read, or None when it is a placeholder."""
    if not isinstance(section, dict):
        return None
    if section.get("mode") in PLACEHOLDER_COLOR_MODES:
        return None
    rgb = section.get("rgb")
    if isinstance(rgb, int) and 0 <= rgb <= 0xFFFFFF:
        return rgb
    return None


def _remembered_color(manager, key: str) -> int | None:
    colors = getattr(manager, "last_colors", None)
    if not isinstance(colors, dict):
        return None
    value = colors.get(key)
    return value if isinstance(value, int) else None


def _remember_color(manager, key: str, value) -> None:
    colors = getattr(manager, "last_colors", None)
    if isinstance(colors, dict) and isinstance(value, int) and 0 <= value <= 0xFFFFFF:
        colors[key] = value


def _read_or_describe(read_fn, describe) -> dict:
    """Read the light back, but never fail an already-applied write over it.

    While a sync slot (Screen color / Music flow) is selected the firmware does
    not answer 0x87/0x88, and the official app never verifies these writes
    either (it just waits ~1 s). When the read-back is unavailable we report the
    values that were written.
    """
    try:
        return _read_after_write(read_fn)
    except HidError as exc:
        if sys.stderr is not None:
            sys.stderr.write(
                f"[light] read-back unavailable, reporting the written values: {exc}\n")
            sys.stderr.flush()
        return describe()


class Handler(BaseHTTPRequestHandler):
    server_version = f"Harmony/{VERSION}"

    def log_message(self, fmt, *args):  # noqa: D401
        # Keep the console useful but not noisy. pythonw has no stderr, and
        # BaseHTTPRequestHandler writes the request log there before sending
        # the response, so a missing stream would break static files.
        if "/api/" in (args[0] if args else ""):
            return
        if sys.stderr is None:
            return
        super().log_message(fmt, *args)

    # ------------------------------------------------------------- responses
    def _send(self, status: int, body: bytes, ctype: str = "application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _json(self, data, status: int = 200):
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def _error(self, exc: Exception, status: int = 503):
        self._json({"error": str(exc)}, status)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8")) if raw else {}

    # ---------------------------------------------------------------- routing
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/status":
                # Reads pause the frame stream (DeviceManager.call), so the
                # status can always come from the device instead of a cache.
                status = DEV.status()
                status["effects"] = _dynamic_hint()
                self._json(status)
                return
            if path == "/api/effects":
                self._json(_dynamic_hint())
                return
            if path == "/api/connection":
                self._json(DEV.connection())
                return
            if path == "/api/startup":
                self._json(startup_state())
                return
            if path == "/api/meta":
                self._json({
                    "version": VERSION,
                    "lightModes": [{"name": n, "label": LIGHT_LABELS.get(n, n)}
                                  for n in LIGHT_MODES if n != "LightMusicFollow3"],
                    "sideLightModes": [{"name": n, "label": LIGHT_LABELS.get(n, n)}
                                       for n in SIDE_LIGHT_MODES if n != "LightMusicFollow3"],
                    "reportRates": REPORT_RATES,
                    "systems": list(SYSTEMS.keys()),
                })
                return
            if path == "/api/keycodes":
                data = (WEB / "keycodes.json").read_bytes()
                self._send(200, data)
                return
            if path == "/api/layout":
                data = (WEB / "layout_ak820.json").read_bytes()
                self._send(200, data)
                return
            if path == "/api/key-colors":
                colors = _colour_map(DEV.call(lambda kb: kb.get_key_colors()), True)
                self._json({"data": base64.b64encode(colors).decode("ascii")})
                return
            if path == "/api/macros":
                qs = parse_qs(parsed.query)
                slot = int(qs.get("slot", ["0"])[0])
                macro = DEV.call(lambda kb: kb.get_macro(slot))
                self._json({"slot": slot, "macro": macro, "maxBytes": MACRO_BYTES, "slots": MACRO_SLOTS})
                return
            if path == "/api/keys/backup":
                self._json(self._keys_backup())
                return
            if path == "/api/keys":
                qs = parse_qs(parsed.query)
                profile = int(qs.get("profile", ["0"])[0])
                layer = int(qs.get("layer", ["0"])[0])
                self._json(self._keys(profile, layer))
                return
            if path == "/api/ping":
                self._json({"ok": True, "app": "Harmony", "version": VERSION,
                            "pid": os.getpid()})
                return
            self._static(path)
        except Exception as exc:  # noqa: BLE001
            if sys.stderr is not None:
                traceback.print_exc()
            self._error(exc)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            body = self._body()
            if path == "/api/reconnect":
                DEV.close()
                self._json(DEV.status())
                return
            if path == "/api/effects":
                # Music sensitivity. Speed comes from the effect's own Speed
                # control; this one scales how hard the bands push.
                if "level" in body:
                    EFFECTS.set_level(float(body["level"]))
                if "speed" in body:
                    EFFECTS.set_speed(int(body["speed"]))
                self._json(_dynamic_hint())
                return
            if path == "/api/shutdown":
                try:
                    EFFECTS.stop()
                except Exception:  # noqa: BLE001
                    pass
                self._json({"ok": True})
                threading.Timer(0.3, self.server.shutdown).start()
                return
            if path == "/api/macros":
                self._json(self._set_macro(body))
                return
            if path == "/api/keys/restore":
                self._json(self._keys_restore(body))
                return
            if path == "/api/light":
                self._json(self._set_light(body))
                return
            if path == "/api/side-light":
                self._json(self._set_side_light(body))
                return
            if path == "/api/key-colors":
                self._json(self._set_key_colors(body))
                return
            if path == "/api/settings":
                self._json(self._settings(body))
                return
            if path == "/api/keys":
                self._json(self._set_key(body))
                return
            if path == "/api/screen/image":
                self._json(self._screen_image(body))
                return
            if path == "/api/screen/clock":
                DEV.call(lambda kb: kb.sync_clock(), write=True)
                self._json({"ok": True})
                return
            if path == "/api/screen/menu":
                auto_cycle = bool(body.get("autoCycle", body.get("enabled", False)))
                seconds = int(body.get("seconds", 10))
                DEV.call(lambda kb: kb.set_screen_playback(auto_cycle, seconds), write=True)
                self._json({"ok": True, "autoCycle": auto_cycle, "seconds": seconds})
                return
            if path == "/api/reset":
                DEV.call(lambda kb: kb.reset(), write=True)
                self._json({"ok": True, "status": DEV.status()})
                return
            if path == "/api/connection":
                mode = str(body.get("mode", "auto"))
                DEV.set_transport(mode)
                status = DEV.status()
                self._json({"ok": True, **DEV.connection(), "status": status})
                return
            if path == "/api/startup":
                self._json({"ok": True, **set_startup(bool(body.get("enabled")))})
                return
            self._json({"error": "Route not found"}, 404)
        except Exception as exc:  # noqa: BLE001
            if sys.stderr is not None:
                traceback.print_exc()
            self._error(exc)

    # ----------------------------------------------------------------- helpers
    def _static(self, path: str):
        if path in ("/", ""):
            path = "/index.html"
        rel = path.lstrip("/")
        candidate = (WEB / rel).resolve()
        try:
            inside = candidate.is_relative_to(WEB.resolve())
        except AttributeError:  # Python < 3.9
            inside = str(candidate).startswith(str(WEB.resolve()) + os.sep)
        if not inside or not candidate.is_file():
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return
        ctype, _ = mimetypes.guess_type(str(candidate))
        ctype = ctype or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self._send(200, candidate.read_bytes(), ctype)

    def _keys(self, profile: int, layer: int) -> dict:
        matrix = DEV.call(lambda kb: kb.get_matrix(profile, layer))
        keys = []
        for key in LAYOUT.get("keys", []):
            idx = key.get("index")
            item = dict(key)
            if idx is None:
                item["current"] = {"type": "none", "label": "—"}
            else:
                group = matrix[idx * 4:idx * 4 + 4]
                item["current"] = decode_group(group)
                item["group"] = list(group)
                item["defaultLabel"] = decode_group(bytes(key.get("default") or [0, 0, 0, 0]))["label"]
                item["remappable"] = key.get("code") != "Fn"
            keys.append(item)
        return {"profile": profile, "layer": layer, "keys": keys}

    def _set_key(self, body: dict) -> dict:
        profile = int(body.get("profile", 0))
        layer = int(body.get("layer", 0))
        idx = int(body["index"])
        key = BY_SLOT.get(idx)
        if key is None:
            raise ValueError("That key does not exist in the map")
        if key.get("code") == "Fn":
            raise ValueError("The Fn key cannot be reassigned from Harmony")
        if body.get("reset"):
            group = key.get("default") or [0, 0, 0, 0]
        elif "group" in body:
            group = list(body["group"])
        elif "hid" in body:
            hid = int(body["hid"])
            if hid <= 0xFF:
                group = [0, 0, hid, 0]
            else:
                group = [(hid >> 24) & 0xFF, (hid >> 16) & 0xFF,
                         (hid >> 8) & 0xFF, hid & 0xFF]
        else:
            raise ValueError("Missing target key")
        DEV.call(lambda kb: kb.set_key_group(profile, idx, group, layer), write=True)
        return {"ok": True}

    def _light_stream(self, key: str, body: dict) -> tuple[str | None, int]:
        status = getattr(DEV, "last_status", None)
        if not isinstance(status, dict):
            status = {}
        desired = {**status, key: body}
        return _dynamic_selection(desired.get("light"))

    def _set_light(self, body: dict) -> dict:
        # Include source selection and cached-state update in the same lighting
        # transaction: concurrent main/side requests must see each other's result.
        with DEV.lock:
            return self._apply_light(body)

    def _apply_light(self, body: dict) -> dict:
        rgb = body.get("rgb", 0xFFFFFF)
        if isinstance(rgb, str):
            rgb = int(rgb.lstrip("#"), 16)
        # Picking an effect, moving a slider or toggling dazzle must not overwrite
        # the colour the keyboard already has. The picker can be stale — for
        # example after the colour was changed on the keyboard itself — so the
        # colour is read back from the device and reused. Only an explicit colour
        # change (no keepColor) sends the value from the form.
        keep_color = bool(body.get("keepColor"))
        mode = body.get("mode", "LightAlwaysOn")
        dynamic = dynamic_mode_for(mode)
        target, stream_speed = self._light_stream("light", {**body, "mode": mode})
        if target:
            # The firmware's Speed value does not reach Harmony's own frame
            # stream, so map it onto the music response (slow <-> smooth).
            EFFECTS.set_speed(stream_speed)

        def write(kb):
            used = int(rgb)
            if keep_color:
                current = kb.get_light()
                candidate = _real_color(current)
                if candidate is None:
                    candidate = _remembered_color(DEV, "light")
                if candidate is not None:
                    used = candidate
            kb.set_light(
                mode,
                brightness=int(body.get("brightness", 4)),
                speed=int(body.get("speed", 2)),
                rgb=used,
                dazzle=bool(body.get("dazzle", False)),
                option=int(body.get("option", 0)),
            )
            return used

        # The read-back has to happen inside the pause too: while the effect
        # stream writes frames on the same interface the firmware does not
        # answer the 0x87 read, which then looks like a write failure.
        with dynamic_light(target):
            used = DEV.call(write, write=True)
            if not isinstance(used, int):
                used = int(rgb)
            if dynamic:
                light = _light_from_body(mode, body, used)
            else:
                light = _read_or_describe(
                    lambda kb: kb.get_light(),
                    lambda: _light_from_body(mode, body, used))
        _remember_color(DEV, "light", used)
        if isinstance(getattr(DEV, "last_status", None), dict):
            DEV.last_status["light"] = light
        return {"ok": True, "light": light, "effects": _dynamic_hint()}

    def _set_key_colors(self, body: dict) -> dict:
        try:
            original = base64.b64decode(body["original"], validate=True)
            edited = base64.b64decode(body["data"], validate=True)
        except (KeyError, ValueError) as exc:
            raise ValueError("Invalid color data") from exc
        if len(original) != 384 or len(edited) != 384:
            raise ValueError("The colour matrix must be 384 bytes")
        allowed = {key["index"] for key in LAYOUT.get("keys", [])
                   if key.get("type") not in ("knob", "knob-group")
                   and isinstance(key.get("index"), int) and 0 <= key["index"] < 126}
        for i in range(384):
            if original[i] != edited[i] and i // 3 not in allowed:
                raise ValueError("Cannot change an unknown position")

        def apply(kb):
            current = _colour_map(kb.get_key_colors(), True)
            if current != original:
                raise ValueError("The keyboard colors changed. Read them again before applying.")
            light = kb.get_light()
            if light is None:
                raise HidError("Could not read the current lighting mode")
            # Keep the real colour before User picture replaces it with its
            # fixed cyan placeholder, so leaving the mode does not repaint cyan.
            _remember_color(DEV, "light", _real_color(light))
            kb.set_key_colors(_colour_map(edited, False))
            if _colour_map(kb.get_key_colors(), True)[:378] != edited[:378]:
                raise HidError("The read-back does not match the colours that were sent")
            kb.set_light("LightUserPicture", brightness=light["brightness"], speed=light["speed"], option=0)
            actual = kb.get_light()
            if actual is None or actual["mode"] != "LightUserPicture":
                raise HidError("Could not confirm that custom mode was enabled")
            return actual
        with dynamic_light():
            light = DEV.call(apply, write=True)
        return {"ok": True, "data": base64.b64encode(edited).decode("ascii"), "light": light}

    def _set_side_light(self, body: dict) -> dict:
        with DEV.lock:
            return self._apply_side_light(body)

    def _apply_side_light(self, body: dict) -> dict:
        mode = body.get("mode", "LightAlwaysOn")
        if mode not in SIDE_LIGHT_MODES:
            raise ValueError("Unsupported side light mode. Music flow and Screen color "
                             "are not supported on the X820 Ultra side strip. "
                             "Choose Off, Always on, Breath, Neon, Wave or Snake.")
        rgb = body.get("rgb", 0xFFFFFF)
        if isinstance(rgb, str):
            rgb = int(rgb.lstrip("#"), 16)
        keep_color = bool(body.get("keepColor"))
        target, stream_speed = self._light_stream("sideLight", {**body, "mode": mode})
        if target:
            EFFECTS.set_speed(stream_speed)

        def write(kb):
            used = int(rgb)
            if keep_color:
                current = kb.get_side_light()
                candidate = _real_color(current)
                if candidate is None:
                    candidate = _remembered_color(DEV, "sideLight")
                if candidate is not None:
                    used = candidate
            kb.set_side_light(
                mode,
                brightness=int(body.get("brightness", 4)),
                speed=int(body.get("speed", 2)),
                rgb=used,
                dazzle=bool(body.get("dazzle", False)),
                option=int(body.get("option", 0)),
            )
            return used

        with dynamic_light(target):
            used = DEV.call(write, write=True)
            if not isinstance(used, int):
                used = int(rgb)
            side_light = _read_or_describe(
                lambda kb: kb.get_side_light(),
                lambda: _side_light_from_body(mode, body, used))
        _remember_color(DEV, "sideLight", used)
        if isinstance(getattr(DEV, "last_status", None), dict):
            DEV.last_status["sideLight"] = side_light
        return {"ok": True, "sideLight": side_light, "effects": _dynamic_hint()}

    def _settings(self, body: dict) -> dict:
        if "profile" in body:
            DEV.call(lambda kb: kb.set_profile(int(body["profile"])), write=True)
        if "reportRate" in body:
            DEV.call(lambda kb: kb.set_report_rate(int(body["reportRate"])), write=True)
        if "debounce" in body:
            DEV.call(lambda kb: kb.set_debounce(int(body["debounce"])), write=True)
        if "system" in body:
            DEV.call(lambda kb: kb.set_os_mode(str(body["system"])), write=True)
        if "sleep" in body:
            s = body["sleep"] or {}
            DEV.call(lambda kb: kb.set_sleep(
                bt=s.get("bt"), wired=s.get("wired"),
                deep_bt=s.get("deepBt"), deep_wired=s.get("deepWired")), write=True)
        status = DEV.status()
        if not status.get("connected") or status.get("errors"):
            raise HidError("Settings were sent but the full state could not be read. "
                           "Reconnect and check the values before trying again.")
        return {"ok": True, "status": status}

    def _screen_image(self, body: dict) -> dict:
        left = int(body["left"]); top = int(body["top"])
        right = int(body["right"]); bottom = int(body["bottom"])
        if not (0 <= left < right <= 128 and 0 <= top < bottom <= 128):
            raise ValueError("Invalid image area")
        try:
            if "frames" in body:
                raw_frames = body["frames"]
                if not isinstance(raw_frames, list) or not raw_frames:
                    raise ValueError("Invalid frame list")
                frames = [base64.b64decode(item, validate=True) for item in raw_frames]
                delay = int(body.get("delay", 0))
            else:
                frames = [base64.b64decode(body["data"])]
                delay = 0
        except (TypeError, ValueError) as exc:
            raise ValueError("Invalid image data") from exc
        if len(frames) > 255:
            raise ValueError("The screen supports at most 255 frames")
        expected = (right - left) * (bottom - top) * 2
        for index, frame in enumerate(frames):
            if len(frame) != expected:
                raise ValueError(f"Wrong size at frame {index} ({len(frame)} != {expected})")
        total = sum(len(frame) for frame in frames)
        if total > 4 * 1024 * 1024:
            raise ValueError("Animation is too large (4 MB maximum)")
        pin = body.get("pin")
        pin = True if pin is None else bool(pin)
        state = {"pinned": False, "pinError": None}

        def upload(kb):
            kb.send_images(frames, left, top, right, bottom, delay)
            if pin:
                # Stay on the page that was just written instead of letting the
                # firmware rotate back to a previous image after a few seconds.
                try:
                    kb.set_screen_playback(False, 1)
                    state["pinned"] = True
                except Exception as exc:  # noqa: BLE001
                    state["pinError"] = str(exc)

        DEV.call(upload, write=True)
        return {"ok": True, "bytes": total, "frames": len(frames),
                "pinned": state["pinned"], "pinError": state["pinError"]}

    def _set_macro(self, body: dict) -> dict:
        slot = int(body.get("slot", 0))
        macro = body.get("macro")
        if not isinstance(macro, dict):
            macro = {"repeat": body.get("repeat", 1), "events": body.get("events", [])}
        saved = DEV.call(lambda kb: kb.set_macro(slot, macro), write=True)
        return {"ok": True, "slot": slot, "macro": saved}

    def _keys_backup(self) -> dict:
        def read_all(kb):
            profiles = {}
            for prof in (0, 1):
                profiles[str(prof)] = {
                    "0": kb.get_matrix(prof, 0).hex(),
                    "1": kb.get_matrix(prof, 1).hex(),
                }
            return profiles
        return {
            "app": "Harmony",
            "kind": "keymaps",
            "version": 1,
            "device": "Attack Shark X820 Ultra",
            "profiles": DEV.call(read_all),
        }

    def _keys_restore(self, body: dict) -> dict:
        profiles = body.get("profiles")
        if not isinstance(profiles, dict) or not profiles:
            raise ValueError("The file does not contain valid key profiles")
        fn_slot = next((k["index"] for k in LAYOUT.get("keys", [])
                        if k.get("code") == "Fn" and isinstance(k.get("index"), int)), 65)
        parsed_matrices: list[tuple[int, int, bytes]] = []
        for prof_str, layers in profiles.items():
            prof = int(prof_str)
            if prof not in (0, 1) or not isinstance(layers, dict):
                continue
            for layer_key, raw_hex in layers.items():
                lay = 0 if str(layer_key) in ("0", "base") else 1 if str(layer_key) in ("1", "fn") else -1
                if lay not in (0, 1) or not isinstance(raw_hex, str):
                    continue
                blob = bytearray(bytes.fromhex(raw_hex.strip()))
                if len(blob) != 512:
                    raise ValueError(f"Profile {prof} layer {lay} matrix is not 512 bytes")
                # Never overwrite the physical Fn key on layer 0.
                if lay == 0 and 0 <= fn_slot < 128:
                    blob[fn_slot * 4:fn_slot * 4 + 4] = bytes([10, 1, 0, 0])
                parsed_matrices.append((prof, lay, bytes(blob)))
        if not parsed_matrices:
            raise ValueError("No valid layers found to restore")

        def apply_all(kb):
            for prof, lay, data in parsed_matrices:
                kb.set_matrix_bulk(prof, lay, data)
                readback = kb.get_matrix(prof, lay)
                if readback != data:
                    raise HidError(f"Verification failed on profile {prof} layer {lay}")
            return len(parsed_matrices)

        restored = DEV.call(apply_all, write=True)
        return {"ok": True, "restoredLayers": restored}


def open_ui(url: str) -> None:
    """Open the local UI as a chromeless app window when Edge/Chrome is available."""
    roots = [
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("LOCALAPPDATA", ""),
    ]
    candidates = []
    for root in roots:
        if not root:
            continue
        candidates += [
            os.path.join(root, "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(root, "Google", "Chrome", "Application", "chrome.exe"),
        ]
    for exe in candidates:
        if os.path.isfile(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1390,900"])
                return
            except OSError:
                continue
    webbrowser.open(url)


def _port_in_use(host: str, port: int) -> bool:
    """True when something already accepts connections on ``host:port``.

    Windows lets a second ``SO_REUSEADDR`` bind share a port instead of raising,
    so the port must be probed explicitly to avoid two instances fighting.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.3)
        return probe.connect_ex((host, port)) == 0


def _probe_harmony(host: str, port: int) -> tuple[bool, int | None]:
    """Whether ``host:port`` is a running Harmony, and its PID when known."""
    try:
        conn = http.client.HTTPConnection(host, port, timeout=0.8)
        try:
            conn.request("GET", "/api/ping")
            reply = json.loads(conn.getresponse().read().decode("utf-8", "replace"))
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return False, None
    if not isinstance(reply, dict):
        return False, None
    if reply.get("app") == "Harmony":
        pid = reply.get("pid")
        return True, pid if isinstance(pid, int) else None
    # Builds before the marker answered {"ok": true} only.
    if reply.get("ok") is True:
        return True, None
    return False, None


def _stop_running(host: str, port: int, pid: int | None) -> None:
    """Replace a previous Harmony: ask it to quit, then force it if it lingers.

    Only called for a server ``/api/ping`` identified as Harmony, so an
    unrelated program that happens to use the port is never terminated.
    """
    try:
        conn = http.client.HTTPConnection(host, port, timeout=0.8)
        try:
            conn.request("POST", "/api/shutdown")
            conn.getresponse().read()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        pass
    deadline = time.time() + 4.0
    while time.time() < deadline:
        if not _port_in_use(host, port):
            return
        time.sleep(0.15)
    if pid is not None:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.time() + 2.0
    while time.time() < deadline and _port_in_use(host, port):
        time.sleep(0.15)


def _reclaim_port(host: str, port: int) -> None:
    """Make sure ``host:port`` is owned by this instance.

    A second launch replaces the previous Harmony on the same port instead of
    drifting to the next one, which is what an installed/one-file build wants.
    """
    if not _port_in_use(host, port):
        return
    found, pid = _probe_harmony(host, port)
    if not found:
        return
    if sys.stdout is not None:
        print(f"Stopping the previous Harmony instance (pid {pid or 'unknown'}) …")
    _stop_running(host, port, pid)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Harmony — X820 Ultra configurator")
    parser.add_argument("--port", type=int, default=8737)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--replace", action="store_true",
                        help="stop a running Harmony and take over the port "
                             "(default: just reopen its window)")
    args = parser.parse_args(argv)

    port = args.port

    # A running Harmony is already animating the effects. Launching again
    # (double-clicking the exe, pressing the launcher) must only bring its
    # window back, never kill the stream: the screen/music effects live in it.
    if not args.replace and _port_in_use(args.host, port):
        running, _pid = _probe_harmony(args.host, port)
        if running:
            url = f"http://{args.host}:{port}/"
            if sys.stdout is not None:
                print(f"Harmony is already running; opening {url}")
            if not args.no_browser:
                open_ui(url)
            return 0

    # Claim the requested port: replace a previous Harmony on it instead of
    # drifting to the next one.
    _reclaim_port(args.host, port)
    for _ in range(20):
        # On Windows a second SO_REUSEADDR bind shares the port instead of
        # failing, so two instances end up fighting over it (the browser then
        # gets ERR_EMPTY_RESPONSE). Probe first and skip a port that answers.
        if not _port_in_use(args.host, port):
            try:
                httpd = ThreadingHTTPServer((args.host, port), Handler)
                break
            except OSError:
                pass
        port += 1
    else:
        raise SystemExit("No free port found")

    url = f"http://{args.host}:{port}/"
    if sys.stdout is not None:
        print(f"Harmony listening on {url}")
        print("[effects] Screen color and Music flow are captured and streamed by "
              "Harmony itself; it talks to the keyboard over USB HID only.")
    # Bring back whatever sync effect the keyboard still has selected, even
    # with --no-browser: the frame stream belongs to this process.
    recovery_stop = threading.Event()
    recovery_thread = threading.Thread(
        target=_recover_effects, args=(recovery_stop,),
        name="harmony-recovery", daemon=True)
    recovery_thread.start()
    if not args.no_browser:
        threading.Timer(0.6, lambda: open_ui(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nClosing…")
    finally:
        recovery_stop.set()
        recovery_thread.join(timeout=5.0)
        try:
            EFFECTS.stop()
        except Exception:  # noqa: BLE001
            pass
        DEV.close()
        httpd.server_close()


if __name__ == "__main__":
    main()
