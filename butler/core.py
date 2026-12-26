"""Protocol implementation for the Attack Shark X820 Ultra / YC3123 family.

The official Electron app talks to the keyboard through WebHID feature reports.
This module reproduces the same 64-byte feature-report protocol with ctypes.
"""
from __future__ import annotations

import datetime as _dt
import threading
import time
from typing import Any

from .hidwin import HidDevice, HidDeviceInfo, HidError, find_keyboard, sleep_ms

# ---------------------------------------------------------------- constants
LIGHT_MODES = [
    "LightOff", "LightAlwaysOn", "LightBreath", "LightNeon", "LightWave",
    "LightRipple", "LightRaindrop", "LightSnake", "LightPressAction",
    "LightConverage", "LightSineWave", "LightKaleidoscope", "LightLineWave",
    "LightUserPicture", "LightLaser", "LightCircleWave", "LightDazzing",
    "LightRainDown", "LightMeteor", "LightPressActionOff", "LightMusicFollow3",
    "LightScreenColor", "LightMusicFollow2", "LightTrain", "LightFireWorks",
    "LightUserColor",
]
LIGHT_LABELS = {
    "LightOff": "Off",
    "LightAlwaysOn": "Solid",
    "LightBreath": "Breathing",
    "LightNeon": "Neon",
    "LightWave": "Wave",
    "LightRipple": "Ripple",
    "LightRaindrop": "Rain",
    "LightSnake": "Snake",
    "LightPressAction": "On press",
    "LightConverage": "Coverage",
    "LightSineWave": "Sine wave",
    "LightKaleidoscope": "Kaleidoscope",
    "LightLineWave": "Line wave",
    "LightUserPicture": "User image",
    "LightLaser": "Laser",
    "LightCircleWave": "Circle wave",
    "LightDazzing": "Dazzle",
    "LightRainDown": "Rain down",
    "LightMeteor": "Meteor",
    "LightPressActionOff": "On press (off)",
    "LightMusicFollow3": "Music 3",
    "LightScreenColor": "Screen color",
    "LightMusicFollow2": "Music flow",
    "LightTrain": "Train",
    "LightFireWorks": "Fireworks",
    "LightUserColor": "User color",
}

# Model-specific sideLightLayout for X820 IDs 3461 and 3922 exposes ONLY 0..5.
# Generic base-class IDs 20..22 can be stored/read back without being rendered.
SIDE_LIGHT_IDS = {
    0: "LightOff", 1: "LightAlwaysOn", 2: "LightBreath", 3: "LightNeon",
    4: "LightWave", 5: "LightSnake",
}
SIDE_LIGHT_MODES = list(SIDE_LIGHT_IDS.values())
SIDE_LIGHT_INDEX = {name: idx for idx, name in SIDE_LIGHT_IDS.items()}
# Decode previously written unsupported settings honestly; never offer/write them.
SIDE_LIGHT_READ_IDS = {
    **SIDE_LIGHT_IDS, 20: "LightMusicFollow3", 21: "LightScreenColor",
    22: "LightMusicFollow2",
}

REPORT_RATES = [8000, 4000, 2000, 1000, 500, 250, 125]
REPORT_RATE_INDEX = {rate: i for i, rate in enumerate(REPORT_RATES)}

SYSTEMS = {"win": 0, "mac": 1, "ios": 2, "android": 3}
SYSTEMS_REV = {v: k for k, v in SYSTEMS.items()}

MAX_SPEED = 4
DAZZLE = 8
NORMAL = 7
MACRO_BYTES = 256
MACRO_SLOTS = 50
COMMON_COLORS = {
    0: 0xFF0000, 1: 0xFF4400, 2: 0xFFFF00, 3: 0x00FF00,
    4: 0x00FFFF, 5: 0x0000FF, 6: 0xFF00FF,
}
# Modes whose 0x87 low nibble is a flag rather than a common-colour index.
LIGHT_FLAG_LOW_MODES = frozenset({
    "LightMusicFollow2", "LightMusicFollow3", "LightScreenColor",
    "LightUserPicture",
})

# ---------------------------------------------------------- 2.4G dongle layer
# Behind the 2.4G dongle the keyboard is a separate channel. These are the raw
# control reports the official page sends through its HID service, captured on
# the wire (they are never YC-checksummed):
DONGLE_PIDS = frozenset({0x5052, 0x5006})
DONGLE_CMD_POKE = 0xFE          # 0xFE 0x40 readies the keyboard channel
DONGLE_POKE_ARG = 0x40
DONGLE_CMD_STATUS = 0xF7        # 0xF7 -> [canRead, battery..., canSend, ...]
DONGLE_CMD_FETCH = 0xFC         # 0xFC pops the keyboard report the dongle queued
DONGLE_CMD_ARM = (0xF6, 0x0A)   # sent once after opening: arms the reply queue

# ``cmd(expect=ANY_REPLY)`` reads a payload that is not a command echo: the 0x8C
# colour blocks, the key matrix and the macro pages return raw data.
ANY_REPLY = object()

# ------------------------------------------------ dynamic effect frames (0x0D/0x0E)
# Decoded from a loopback capture of the official driver's stack while it
# streamed to the keyboard (see docs/PROTOCOL.md §4.13).  The two sync slots are
# *not* the old 0x0F 21x6 RGB frame: they are plain 64-byte reports written
# about 30 times a second.
MUSIC_BANDS = 42                # audio bands, quantised to 0..6 (7 steps)
MUSIC_LEVEL_MAX = 6
CMD_MUSIC_FLOW = 0x0D           # 42 band levels
CMD_SCREEN_COLOR = 0x0E         # one RGB triple
DONGLE_CHANNEL_MUSIC = 0x16     # 0xFE 0x16 precedes every 0x0D over 2.4G
DONGLE_CHANNEL_SCREEN = 0x08    # 0xFE 0x08 precedes every 0x0E over 2.4G

# How long the 0xA5 header waits for the screen to say it is ready. The official
# driver polls ten times with 100 ms; the receiver answers on the first poll.
SCREEN_READY_SECONDS = 2.5


def encode_music_flow(levels, dongle: bool = False) -> bytes:
    """Encode 42 band levels into the 64-byte payload of a 0x0D report.

    Over the cable the levels go one per byte after the YC checksum, so the
    report is ``00 0D 00*6 F2 L0..L41 00*14`` on the wire.  Behind the 2.4G
    dongle the same 42 levels are packed two per byte (4 bits each) and the
    report is sent raw: ``00 0D B0..B20 00*42``.  Both layouts were captured
    from the official stack.
    """
    values = [max(0, min(MUSIC_LEVEL_MAX, int(v))) for v in list(levels)[:MUSIC_BANDS]]
    values += [0] * (MUSIC_BANDS - len(values))
    if dongle:
        packed = bytes((values[i * 2] << 4) | values[i * 2 + 1]
                       for i in range(MUSIC_BANDS // 2))
        return bytes([CMD_MUSIC_FLOW]) + packed + bytes(64 - 1 - len(packed))
    return (bytes([CMD_MUSIC_FLOW]) + bytes(6) + bytes([255 - CMD_MUSIC_FLOW])
            + bytes(values) + bytes(64 - 8 - MUSIC_BANDS))


def encode_screen_color(rgb, dongle: bool = False) -> bytes:  # noqa: ARG001
    """Encode one RGB triple into the 64-byte payload of a 0x0E report.

    Only one layout was ever captured, and it carries no checksum: ``00 0E R G
    B`` followed by zeros. It is used on both transports; the earlier cable
    variant with a checksum at byte 7 was an inference and made the keyboard
    flicker over the cable.
    """
    r, g, b = (max(0, min(255, int(v))) for v in tuple(rgb)[:3])
    return bytes([CMD_SCREEN_COLOR, r, g, b]) + bytes(60)


def encode_macro(macro: dict[str, Any] | None) -> bytes:
    """Encode a macro dict `{repeat, events}` into the 256-byte YC3123 blob."""
    data = macro or {}
    repeat = max(1, min(65535, int(data.get("repeat", 1) or 1)))
    out = bytearray([repeat & 0xFF, (repeat >> 8) & 0xFF])
    for event in data.get("events") or []:
        kind = event.get("kind", "key")
        delay = max(0, min(65535, int(event.get("delayMs", 0) or 0)))
        if kind == "mouseMove":
            dx = max(-127, min(127, int(event.get("dx", 0) or 0))) & 0xFF
            dy = max(-127, min(127, int(event.get("dy", 0) or 0))) & 0xFF
            if 1 <= delay <= 127:
                out.extend([0xF9, (delay << 1) & 0xFF, dx, dy])
            else:
                out.extend([0xF9, 0, dx, dy, delay & 0xFF, (delay >> 8) & 0xFF])
            continue
        pressed = bool(event.get("pressed", True))
        high = 0x80 if pressed else 0x00
        if kind == "mouseButton":
            button = max(0, min(4, int(event.get("button", 0) or 0)))
            code = 0xF0 + button
        else:
            code = max(4, min(239, int(event.get("usage", 4) or 4)))
        if 1 <= delay <= 127:
            out.extend([code, high | delay])
        else:
            out.extend([code, high, delay & 0xFF, (delay >> 8) & 0xFF])
    if len(out) > MACRO_BYTES - 4:
        raise ValueError(f"Macro exceeds the {MACRO_BYTES - 4}-byte limit ({len(out)} bytes)")
    out.extend(bytes(MACRO_BYTES - len(out)))
    return bytes(out[:MACRO_BYTES])


def decode_macro(blob: bytes | bytearray) -> dict[str, Any]:
    """Decode a 256-byte YC3123 macro blob into `{repeat, events}`."""
    raw = bytes(blob or b"").ljust(MACRO_BYTES, b"\0")[:MACRO_BYTES]
    repeat = raw[0] | (raw[1] << 8)
    if repeat <= 0:
        repeat = 1
    events: list[dict[str, Any]] = []
    i = 2
    while i + 1 < len(raw):
        code = raw[i]
        if code == 0:
            break
        if code == 0xF9:
            if i + 3 >= len(raw):
                break
            dx = raw[i + 2] - 256 if raw[i + 2] >= 128 else raw[i + 2]
            dy = raw[i + 3] - 256 if raw[i + 3] >= 128 else raw[i + 3]
            if raw[i + 1] != 0:
                delay = raw[i + 1] >> 1
                i += 4
            else:
                if i + 5 >= len(raw):
                    break
                delay = raw[i + 4] | (raw[i + 5] << 8)
                i += 6
            events.append({"kind": "mouseMove", "dx": dx, "dy": dy, "delayMs": delay})
            continue
        pressed = bool(raw[i + 1] & 0x80)
        low = raw[i + 1] & 0x7F
        if low != 0:
            delay = low
            i += 2
        else:
            if i + 3 >= len(raw):
                break
            delay = raw[i + 2] | (raw[i + 3] << 8)
            i += 4
        if 4 <= code <= 239:
            events.append({"kind": "key", "usage": code, "pressed": pressed, "delayMs": delay})
        elif 0xF0 <= code <= 0xF4:
            events.append({"kind": "mouseButton", "button": code - 0xF0, "pressed": pressed, "delayMs": delay})
        else:
            break
    return {"repeat": repeat, "events": events}


def rgb_to_num(r: int, g: int, b: int) -> int:
    return (r << 16) | (g << 8) | b


def num_to_rgb(n: int) -> tuple[int, int, int]:
    return (n >> 16) & 255, (n >> 8) & 255, n & 255


def u16(b: bytes, off: int) -> int:
    return b[off] | (b[off + 1] << 8)


def u32(b: bytes, off: int) -> int:
    return b[off] | (b[off + 1] << 8) | (b[off + 2] << 16) | (b[off + 3] << 24)


class Keyboard:
    """One open handle to the keyboard's vendor HID collection."""

    def __init__(self, info: HidDeviceInfo | None = None):
        if info is None:
            info = find_keyboard()
        if info is None:
            raise HidError(
                "Keyboard not found. Connect the X820 Ultra over USB "
                "(the 2.4G receiver works too) and try again.")
        self.info = info
        self.dev = HidDevice(info)
        self.lock = threading.RLock()
        self._last_io = 0.0
        # 2.4G dongle transport state (see _dongle_guard below).
        self.dongle = info.pid in DONGLE_PIDS
        self._dongle_on: bool | None = None

    def close(self) -> None:
        with self.lock:
            self.dev.close()

    # ------------------------------------------------------------ transport
    def _encode(self, cmd: bytes | bytearray | list[int], bit: int) -> bytes:
        data = bytearray(cmd)
        if len(data) < 9:
            data += bytes(9 - len(data))
        if bit == 7:
            data[7] = 255 - (sum(data[:7]) & 0xFF)
        elif bit == 8:
            data[8] = 255 - (sum(data[:8]) & 0xFF)
        if len(data) < 64:
            data += bytes(64 - len(data))
        return bytes(data)

    def _send(self, cmd, bit: int = 7) -> None:
        self._dongle_guard("can_send")
        self.dev.set_feature(self._encode(cmd, bit))

    def _read(self, delay: float = 0.012) -> bytes:
        if self.dongle:
            self._dongle_guard("can_read")
        if delay:
            time.sleep(delay)
        return self.dev.get_feature(65)

    def _read_reply(self, expect: int | None = None, delay: float = 0.03,
                    tries: int = 6) -> bytes:
        """Read the keyboard's answer, fetching it from the 2.4G dongle.

        Decoded from the official stack (capture of `hid.HidService`): after the
        command it polls ``0xF7`` and, once the dongle reports a queued report,
        sends ``0xFC`` and reads the reply. Without the ``0xFC`` step the dongle
        keeps answering with its own status frame, which is why reads looked
        impossible over 2.4G. ``expect=None`` accepts any payload (the six 0x8C
        blocks, the matrix and the macro pages are raw data, not an echo).
        """
        if not getattr(self, "dongle", False) or getattr(self, "_dongle_on", None) is False:
            # Cable: the reply is the current feature report. A stale frame can
            # still occupy it (the last sync frame written before a replug), so
            # give the keyboard a few fast chances before declaring a mismatch.
            last: bytes = b""
            for attempt in range(tries if expect is not None else 1):
                last = self._read(delay if attempt == 0 else 0.006)
                if expect is None or (last and last[0] == expect):
                    return last
            return last
        last = b""
        for attempt in range(tries):
            if delay:
                time.sleep(delay if attempt else 0.01)
            self._raw_send((DONGLE_CMD_STATUS,))
            sleep_ms(10)
            status = self._raw_read()
            if expect is not None and status and status[0] == expect:
                return status                      # the reply arrived directly
            if status and status[0] == 1:           # canRead: a report is queued
                self._raw_send((DONGLE_CMD_FETCH,))
                sleep_ms(10)
                last = self._raw_read()
                if expect is None or (last and last[0] == expect):
                    return last
                last = last or status
            else:
                last = status or last
        return last

    # ------------------------------------------------------ 2.4G dongle layer
    def _raw_send(self, payload) -> None:
        """Send a dongle control report verbatim (no YC checksum)."""
        if isinstance(payload, int):
            payload = (payload,)
        data = bytearray(payload)
        if len(data) < 64:
            data += bytes(64 - len(data))
        self.dev.set_feature(bytes(data))

    def _raw_read(self) -> bytes:
        return self.dev.get_feature(65)

    def _dongle_probe(self) -> bool:
        """True when the dongle answers the 0xF7 status report at all.

        Some firmwares present the vendor collection without the dongle control
        protocol; in that case we leave the raw path untouched. When it does
        answer, ``0xF6 0x0A`` is sent once: captured from the official stack,
        and without it ``canRead`` stays 0 and no reply is ever queued.
        """
        self._raw_send((DONGLE_CMD_POKE, DONGLE_POKE_ARG))
        for _ in range(3):
            sleep_ms(50)
            self._raw_send((DONGLE_CMD_STATUS,))
            sleep_ms(10)
            reply = self._raw_read()
            if reply and any(reply[:8]):
                self._raw_send(DONGLE_CMD_ARM)
                sleep_ms(20)
                self._raw_send((DONGLE_CMD_POKE, DONGLE_POKE_ARG))
                return True
        return False

    def _dongle_status(self) -> dict[str, bool]:
        self._raw_send((DONGLE_CMD_STATUS,))
        sleep_ms(10)
        reply = self._raw_read()
        return {
            "can_read": bool(reply) and reply[0] == 1,
            "can_send": len(reply) > 5 and reply[5] == 1,
        }

    def get_battery(self) -> int | None:
        """Keyboard battery from receiver status, or None when unavailable.

        No wired query is known. Treat zero conservatively as unknown (the
        receiver can report it before receiving a battery update).
        """
        if not self.dongle:
            return None
        with self.lock:
            if self._dongle_on is None:
                self._dongle_on = self._dongle_probe()
            if not self._dongle_on:
                return None
            self._raw_send((DONGLE_CMD_STATUS,))
            sleep_ms(10)
            reply = self._raw_read()
        # Reject short/stale keyboard replies rather than treating their second
        # byte (e.g. a profile number) as a battery percentage.
        if len(reply) < 6 or reply[0] not in (0, 1) or reply[5] not in (0, 1):
            return None
        level = reply[1]
        return level if 1 <= level <= 100 else None

    def _dongle_guard(self, want: str) -> None:
        """Mirror the official page's 2.4G handshake before a report.

        Captured from qmk.top on the dongle: before a write it sends
        ``0xFE 0x40`` to ready the keyboard channel and then polls ``0xF7``
        (canSend / canRead); it does not use the older 0xF6/0xFC pair. Without
        this the raw report reaches the dongle but not the keyboard, which is
        why 0x87/0x88 read-backs and the sync slots failed only over 2.4G.
        """
        if not self.dongle:
            return
        if self._dongle_on is None:
            self._dongle_on = self._dongle_probe()
        if not self._dongle_on:
            return
        if want == "can_send":
            self._raw_send((DONGLE_CMD_POKE, DONGLE_POKE_ARG))
        for _ in range(5):
            if self._dongle_status()[want]:
                return
            sleep_ms(40)

    def cmd(self, payload, bit: int = 7, delay: float = 0.012,
            retries: int = 2, expect: int | None | object = None) -> bytes:
        """Send a feature report and read the response.

        Retries when the first response byte is not the expected command.
        ``expect=ANY_REPLY`` reads a payload that is not a command echo (colour
        blocks, matrix, macro pages) through the same path.
        """
        last: bytes | None = None
        for attempt in range(retries + 1):
            with self.lock:
                self._send(payload, bit)
                if expect is None:
                    last = self._read(delay)
                elif expect is ANY_REPLY:
                    last = self._read_reply(None, delay)
                else:
                    last = self._read_reply(expect, delay)
            if expect is None or expect is ANY_REPLY or (last and last[0] == expect):
                return last
            if attempt < retries:
                sleep_ms(20)
        if getattr(self, "dongle", False):
            raise HidError(
                f"The 2.4G receiver did not return the reply for "
                f"0x{payload[0]:02X} (got {last[:6].hex(' ') if last else 'nothing'}). "
                f"Not every command is answered over the wireless receiver; "
                f"connect the cable to read that value.")
        detail = last[:8].hex(" ") if last else "nothing"
        raise HidError(f"Unexpected keyboard response for command "
                       f"0x{payload[0]:02X} (got {detail})")

    # ------------------------------------------------------------- identity
    def get_device_id(self) -> int | None:
        r = self.cmd([143], expect=143, retries=3)
        if r and r[0] == 143:
            version = u32(r, 1)
            return None if version == 0xFFFFFFFF else version
        return None

    def get_identity(self) -> tuple[int | None, int | None]:
        r = self.cmd([143], expect=143, retries=3)
        version = u32(r, 1)
        usb = (r[8] << 8) | r[7]
        return (None if version == 0xFFFFFFFF else version, usb or None)

    def get_usb_version(self) -> int | None:
        r = self.cmd([143], expect=143, retries=3)
        if r and r[0] == 143:
            v = (r[8] << 8) | r[7]
            return v or None
        return None

    def get_rf_version(self) -> int | None:
        r = self.cmd([128], expect=128)
        if r and r[0] == 128:
            v = u16(r, 1)
            return v or None
        return None

    def get_oled_version(self) -> dict[str, int | None]:
        r = self.cmd([173], expect=173)
        if r and r[0] == 173:
            oled = u16(r, 1)
            flash = u16(r, 3)
            return {"oled": oled or None, "flash": flash or None}
        return {"oled": None, "flash": None}

    def get_profile(self) -> int | None:
        r = self.cmd([132], expect=132)
        return r[1] if r and r[0] == 132 else None

    def set_profile(self, profile: int) -> bool:
        profile = max(0, min(3, int(profile)))
        ok = bool(self.cmd([4, profile], expect=None, retries=0))
        time.sleep(0.12)
        return ok

    # -------------------------------------------------------------- reports
    def get_report_rate(self) -> int | None:
        r = self.cmd([131], expect=131)
        if r and r[0] == 131:
            idx = r[2]
            return REPORT_RATES[idx] if idx < len(REPORT_RATES) else None
        return None

    def set_report_rate(self, rate: int) -> bool:
        if rate not in REPORT_RATE_INDEX:
            raise ValueError("Invalid speed")
        self.cmd([3, 0, REPORT_RATE_INDEX[rate]], expect=None, retries=0)
        time.sleep(0.12)
        return True

    def get_debounce(self) -> int | None:
        r = self.cmd([134], expect=134)
        return r[1] if r and r[0] == 134 else None

    def set_debounce(self, ms: int) -> bool:
        ms = max(0, min(20, int(ms)))
        self.cmd([6, ms], expect=None, retries=0)
        time.sleep(0.12)
        return True

    # -------------------------------------------------------------- lighting
    @staticmethod
    def _parse_light(r: bytes) -> dict[str, Any] | None:
        if not r or r[0] != 135:
            return None
        idx = r[1]
        name = LIGHT_MODES[idx] if idx < len(LIGHT_MODES) else f"Mode {idx}"
        speed = MAX_SPEED - r[2]
        bright = r[3]
        option = r[4] >> 4
        low = r[4] & 0x0F
        rgb = rgb_to_num(r[5], r[6], r[7])
        # The firmware sometimes reports a "common colour" index instead of RGB.
        # In the music modes and in Screen color / User picture the low nibble is
        # a flag, not an index (0 or 4 for dazzle in music modes, 0 for the other
        # two). 4 is also the cyan index, so Music flow used to read back as cyan
        # and the next effect was painted with it.
        if (name not in LIGHT_FLAG_LOW_MODES
                and low not in (DAZZLE, NORMAL) and low in COMMON_COLORS):
            rgb = COMMON_COLORS[low]
        if rgb == 0xFB00CB:
            rgb = 0xFFFFFF
        return {
            "mode": name,
            "label": LIGHT_LABELS.get(name, name),
            "modeIndex": idx,
            "brightness": bright,
            "speed": max(0, min(MAX_SPEED, speed)),
            "option": option,
            "rgb": rgb,
            "dazzle": low == 0 if name in ("LightMusicFollow3", "LightMusicFollow2") else low == DAZZLE,
            "raw": r[:9].hex(" "),
        }

    def get_light(self) -> dict[str, Any] | None:
        # The 2.4G dongle answers slower than a cable and drops a reply now and
        # then; retry with growing delays instead of failing the whole request.
        for delay in (0.03, 0.08, 0.15):
            for _ in range(2):
                try:
                    parsed = self._parse_light(self.cmd([135], expect=135, delay=delay, retries=2))
                except HidError:
                    parsed = None
                if parsed is not None:
                    return parsed
                sleep_ms(80)
        return None

    def _looks_like_dongle_status(self, data: bytes) -> bool:
        """True for the receiver's own status frame (not a keyboard payload)."""
        if not getattr(self, "dongle", False) or len(data) < 8:
            return False
        return data[0] in (0, 1) and data[2] == 0 and data[3] == 0 and data[6] == 1

    def _require_payload(self, data: bytes, what: str) -> bytes:
        """Reject the dongle's status frame with a message that says what to do."""
        if self._looks_like_dongle_status(data):
            raise HidError(
                f"The 2.4G receiver does not return the {what}: the keyboard only "
                f"answers it over the USB cable. Connect the cable to read it.")
        return data

    def get_key_colors(self) -> bytes:
        """Read the six raw RGB blocks for custom lighting slot zero."""
        blocks = []
        for chunk in range(6):
            data = self.cmd([140, 0, 255, chunk], expect=ANY_REPLY, retries=0)
            if len(data) != 64:
                raise HidError("Incomplete response while reading colors")
            blocks.append(self._require_payload(data, "colour map"))
        return b"".join(blocks)

    def set_key_colors(self, data: bytes) -> None:
        """Send the 378-byte user-picture payload used by the official driver."""
        if len(data) != 384:
            raise ValueError("The colour matrix must be 384 bytes")
        for chunk in range(7):
            piece = data[chunk * 56:min((chunk + 1) * 56, 378)]
            header = bytes([12, 0, 255, chunk, len(piece), int(chunk == 6), 0, 0])
            with self.lock:
                self._send(header + piece.ljust(56, b"\0"), 7)
            sleep_ms(5)
        sleep_ms(120)

    def set_light(self, mode: str | int, brightness: int = 4, speed: int = 2,
                  rgb: int = 0xFFFFFF, dazzle: bool = False,
                  option: int = 0) -> bool:
        idx = LIGHT_MODES.index(mode) if isinstance(mode, str) else int(mode)
        if idx < 0 or idx >= len(LIGHT_MODES):
            raise ValueError("Invalid light mode")
        bright = max(0, min(4, int(brightness)))
        spd = max(0, min(MAX_SPEED, int(speed)))
        opt = max(0, min(15, int(option)))
        mode_byte = (opt << 4) | (DAZZLE if dazzle else NORMAL)
        name = LIGHT_MODES[idx]
        if name == "LightUserPicture":
            mode_byte = opt << 4
        elif name in ("LightMusicFollow3", "LightMusicFollow2"):
            mode_byte = (opt << 4) | (0 if dazzle else 4)
        elif name == "LightScreenColor":
            mode_byte = 0
        r, g, b = num_to_rgb(rgb)
        if name == "LightUserPicture":
            r, g, b = 0, 200, 200
        e = bytearray(9)
        e[0] = 7
        e[1] = idx
        e[2] = MAX_SPEED - spd
        e[3] = bright
        e[4] = mode_byte
        e[5], e[6], e[7] = r, g, b
        self.cmd(e, bit=8, expect=None, retries=0)
        time.sleep(0.12)
        return True

    @staticmethod
    def _parse_side_light(r: bytes) -> dict[str, Any] | None:
        if len(r) < 9 or r[0] != 136:
            return None
        idx = r[1]
        name = SIDE_LIGHT_READ_IDS.get(idx, f"Mode {idx}")
        return {
            "mode": name,
            "supported": idx in SIDE_LIGHT_IDS,
            "label": LIGHT_LABELS.get(name, name),
            "modeIndex": idx,
            "speed": r[2],
            "brightness": r[3],
            "option": r[4] >> 4,
            "rgb": rgb_to_num(r[5], r[6], r[7]),
            "dazzle": (r[4] & 0x0F) == (
                0 if name in ("LightMusicFollow2", "LightMusicFollow3") else DAZZLE),
            "raw": r[:9].hex(" "),
        }

    def get_side_light(self) -> dict[str, Any] | None:
        for delay in (0.03, 0.08, 0.15):
            for _ in range(2):
                try:
                    parsed = self._parse_side_light(self.cmd([136], expect=136, delay=delay, retries=2))
                except HidError:
                    parsed = None
                if parsed is not None:
                    return parsed
                sleep_ms(80)
        return None

    def set_side_light(self, mode: str | int, brightness: int = 4, speed: int = 2,
                       rgb: int = 0xFFFFFF, dazzle: bool = False,
                       option: int = 0) -> bool:
        idx = SIDE_LIGHT_INDEX.get(mode, -1) if isinstance(mode, str) else int(mode)
        if idx not in SIDE_LIGHT_IDS:
            raise ValueError("Unsupported side light mode. X820 Ultra side lighting "
                             "supports Off, Always on, Breath, Neon, Wave and Snake; "
                             "Music flow and Screen color are main-key effects only.")
        bright = max(0, min(4, int(brightness)))
        spd = max(0, min(MAX_SPEED, int(speed)))
        opt = max(0, min(15, int(option)))
        n = idx
        mode_byte = (opt << 4) | (DAZZLE if dazzle else NORMAL)
        name = SIDE_LIGHT_IDS[idx]
        if name == "LightNeon":
            mode_byte = 8
        r, g, b = num_to_rgb(rgb)
        e = bytearray(9)
        e[0] = 8
        e[1] = n
        e[2] = spd
        e[3] = bright
        e[4] = mode_byte
        e[5], e[6], e[7] = r, g, b
        self.cmd(e, bit=8, expect=None, retries=0)
        time.sleep(0.12)
        return True

    # ------------------------------------------------- dynamic effect frames
    def send_effect_frame(self, payload: bytes, channel: int) -> None:
        """Write one 0x0D/0x0E frame, poking the 2.4G channel first.

        The official stack sends ``0xFE <channel>`` immediately before every
        streamed report (``0x16`` for Music flow, ``0x08`` for Screen color) and
        no ``0xF7`` poll, which keeps the ~30 Hz cadence. Over the cable the same
        report goes out bare.
        """
        with self.lock:
            if self.dongle:
                if self._dongle_on is None:
                    self._dongle_on = self._dongle_probe()
                if self._dongle_on:
                    self._raw_send((DONGLE_CMD_POKE, channel))
            self._raw_send(payload)

    # --------------------------------------------------------------- options
    def get_kb_option(self) -> dict[str, Any] | None:
        r = self.cmd([137], expect=137)
        if not r or r[0] != 137:
            return None
        system = SYSTEMS_REV.get(r[1], "win")
        return {
            "system": system,
            "fnIndex": r[2],
            "flag": bool(r[3]),
            "rtStab": 0 if r[4] > 5 else r[4] * 25,
            "wasdSwap": r[5] == 1,
        }

    def set_os_mode(self, system: str) -> bool:
        if system not in SYSTEMS:
            raise ValueError("Invalid system")
        cur = self.get_kb_option()
        if cur is None:
            raise HidError("Could not read the current keyboard options")
        e = bytearray(8)
        e[0] = 9
        e[1] = SYSTEMS[system]
        e[2] = int(cur.get("fnIndex", 0))
        e[3] = 1 if cur.get("flag") else 0
        e[4] = int(cur.get("rtStab", 0)) // 25
        e[5] = 1 if cur.get("wasdSwap") else 0
        self.cmd(e, expect=None, retries=0)
        time.sleep(0.12)
        return True

    def get_sleep(self) -> dict[str, int] | None:
        r = self.cmd([145], expect=145)
        if not r or r[0] != 145:
            return None
        return {
            "bt": u16(r, 8),
            "wired": u16(r, 10),
            "deepBt": u16(r, 12),
            "deepWired": u16(r, 14),
        }

    def set_sleep(self, bt: int | None = None, wired: int | None = None,
                  deep_bt: int | None = None, deep_wired: int | None = None) -> bool:
        cur = self.get_sleep()
        if cur is None:
            raise HidError("Could not read the current sleep settings")
        vals = {
            "bt": cur["bt"] if bt is None else max(0, min(64800, int(bt))),
            "wired": cur["wired"] if wired is None else max(0, min(64800, int(wired))),
            "deepBt": cur["deepBt"] if deep_bt is None else max(0, min(64800, int(deep_bt))),
            "deepWired": cur["deepWired"] if deep_wired is None else max(0, min(64800, int(deep_wired))),
        }
        e = bytearray(16)
        e[0] = 17
        for off, key in ((8, "bt"), (10, "wired"), (12, "deepBt"), (14, "deepWired")):
            e[off] = vals[key] & 0xFF
            e[off + 1] = (vals[key] >> 8) & 0xFF
        self.cmd(e, expect=None, retries=0)
        time.sleep(0.12)
        return True

    # ---------------------------------------------------------------- screen
    def sync_clock(self, when: _dt.datetime | None = None) -> bool:
        when = when or _dt.datetime.now()
        e = bytearray(16)
        e[0] = 40
        e[8] = (when.year >> 8) & 0xFF
        e[9] = when.year & 0xFF
        e[10] = when.month
        e[11] = when.day
        e[12] = when.hour
        e[13] = when.minute
        e[14] = when.second
        self.cmd(e, expect=None, retries=0, delay=0.03)
        return True

    def set_screen_playback(self, auto_cycle: bool, seconds: int = 10) -> bool:
        """Set the screen playback mode.

        The vendor driver calls this `setScreenMenu`, but 0x2F actually chooses
        between staying on a page (0) and rotating pages every N seconds (1).
        """
        self.cmd([47, 1 if auto_cycle else 0, max(1, min(255, int(seconds)))],
                 expect=None, retries=0, delay=0.03)
        return True

    def set_screen_menu(self, enabled: bool, seconds: int = 10) -> bool:
        """Backward-compatible alias for the old (incorrect) menu naming."""
        return self.set_screen_playback(enabled, seconds)

    def _screen_start(self, data_len: int, left: int, top: int, right: int,
                      bottom: int, frame: int = 0, frames: int = 1,
                      delay: int = 0) -> None:
        """Send the 0xA5 header that prepares one frame or an animation.

        The acknowledgement is the only exchange that behaves differently on the
        two transports:

        * **Cable** — the feature report holds ``A5 01`` (ready) and the pixels
          can follow immediately.
        * **2.4G receiver** — ``A5 01`` is never handed over. Right after the
          header the receiver reports ``canRead`` once and the ``0xFC`` fetch
          returns an **echo of the header we just sent** (``A5 00 01 ...``,
          measured on hardware), so a check on byte 1 can never pass over the
          dongle. That is what made every wireless upload fail with "the screen
          did not confirm the image" while the cable worked.

        Two consequences, both fixed here: the header is sent **once** (every
        repeat restarts the transfer and clears the screen again, which is also
        why a failed wireless upload left a blank display), and on the receiver
        the echo counts as the go-ahead. The cable keeps the strict ``A5 01``
        check it has always used.
        """
        meta = bytearray(64)
        meta[0] = 165
        meta[1] = frame & 0xFF          # currentFrame
        meta[2] = frames & 0xFF         # frameNum
        meta[3] = delay & 0xFF          # frameDelay (ms, as used by the driver)
        meta[4] = data_len & 0xFF
        meta[5] = (data_len >> 8) & 0xFF
        meta[6] = 0
        meta[8] = left & 0xFF
        meta[9] = top & 0xFF
        meta[10] = right & 0xFF
        meta[11] = bottom & 0xFF
        meta[12] = (left >> 8) & 0xFF
        meta[13] = (top >> 8) & 0xFF
        meta[14] = (right >> 8) & 0xFF
        meta[15] = (bottom >> 8) & 0xFF
        meta[16] = (data_len & 0xFFFFFF) >> 16
        meta[17] = (data_len >> 24) & 0xFF
        meta[18] = 0

        ready = False
        with self.lock:
            self._send(meta, 7)
            deadline = time.monotonic() + SCREEN_READY_SECONDS
            while time.monotonic() < deadline:
                if not getattr(self, "dongle", False):
                    reply = self._read(0.05)
                    if len(reply) > 1 and reply[0] == 165 and reply[1] == 1:
                        ready = True
                        break
                    continue
                # Receiver: poll 0xF7 and fetch the queued report with 0xFC.
                self._raw_send((DONGLE_CMD_STATUS,))
                sleep_ms(10)
                status = self._raw_read()
                if not status:
                    continue
                if len(status) > 1 and status[0] == 165:
                    ready = True                  # the reply arrived directly
                    break
                if status[0] != 1:                # canRead still 0
                    sleep_ms(20)
                    continue
                # The channel select has to be repeated before the fetch: without
                # the 0xFE 0x40 poke the receiver answers with its own status.
                self._raw_send((DONGLE_CMD_POKE, DONGLE_POKE_ARG))
                sleep_ms(5)
                self._raw_send((DONGLE_CMD_FETCH,))
                sleep_ms(10)
                reply = self._raw_read()
                if len(reply) > 1 and reply[0] == 165:
                    ready = True                  # A5 01 (cable) or the echo
                    break
                sleep_ms(20)
        if not ready:
            raise HidError(
                "The screen did not confirm the upload. The header was sent, so "
                "the screen may be blank until the next successful upload. Over "
                "the 2.4G receiver, keep the keyboard in range and press a key to "
                "wake it before uploading again.")

    def _screen_frame(self, data: bytes, frame: int, frames: int, delay: int) -> None:
        """Send one 0x25 frame, split into 56-byte chunks."""
        chunk_size = 56
        total = (len(data) + chunk_size - 1) // chunk_size
        header = bytearray(8)
        header[0] = 37
        header[1] = frame & 0xFF
        header[2] = frames & 0xFF
        header[3] = delay & 0xFF
        for i in range(total):
            piece = data[i * chunk_size:(i + 1) * chunk_size]
            header[4] = i & 0xFF
            header[5] = (i >> 8) & 0xFF
            header[6] = len(piece)
            payload = bytes(header) + piece + bytes(chunk_size - len(piece))
            # A 128x128 frame is ~590 reports; one busy report must not throw
            # away the whole upload, so retry it once before giving up.
            for attempt in range(2):
                try:
                    with self.lock:
                        self._send(payload, 7)
                    break
                except HidError:
                    if attempt:
                        raise HidError(
                            f"Screen upload stopped at chunk {i + 1} of {total} "
                            f"for frame {frame + 1} of {frames}")
                    sleep_ms(25)
            sleep_ms(2)

    def send_images(self, frames: list[bytes], left: int, top: int, right: int,
                    bottom: int, delay: int = 0) -> bool:
        """Upload one image or an animation (0xA5 once + one 0x25 set per frame)."""
        if not frames:
            raise ValueError("No hay cuadros para enviar")
        if len(frames) > 255:
            raise ValueError("The screen supports at most 255 frames")
        if not (0 <= left < right <= 128 and 0 <= top < bottom <= 128):
            raise ValueError("Invalid image area")
        expected = (right - left) * (bottom - top) * 2
        for index, frame in enumerate(frames):
            if len(frame) != expected:
                raise ValueError(f"Wrong frame size at frame {index}")
        delay = max(0, min(255, int(delay)))
        self._screen_start(expected, left, top, right, bottom,
                           frame=0, frames=len(frames), delay=delay)
        for index, frame in enumerate(frames):
            self._screen_frame(frame, index, len(frames), delay)
        sleep_ms(100)
        return True

    def send_image(self, data: bytes, left: int, top: int, right: int,
                   bottom: int, delay: int = 0) -> bool:
        """Upload one RGB565 frame. Data must be column-major, big-endian."""
        return self.send_images([data], left, top, right, bottom, delay)

    # --------------------------------------------------------------- matrix
    def get_matrix(self, profile: int = 0, layer: int = 0) -> bytes:
        out = bytearray()
        for chunk in range(8):
            # Matrix responses are raw 64-byte data, not command-echo packets.
            r = self.cmd([138, profile, 255, chunk, layer], expect=ANY_REPLY, retries=0)
            if len(r) < 64:
                raise HidError("Incomplete response while reading the key matrix")
            out += self._require_payload(r[:64], "key matrix")
        return bytes(out)

    def set_key_group(self, profile: int, slot: int, group: list[int] | bytes,
                      layer: int = 0, save: bool = True) -> bool:
        if slot < 0 or slot > 127:
            raise ValueError("Invalid key position")
        if len(group) != 4:
            raise ValueError("Key group must be 4 bytes")
        e = bytearray(12)
        e[0] = 10
        e[1] = max(0, min(3, int(profile)))
        e[2] = slot
        e[5] = 1 if save else 0
        e[6] = max(0, min(3, int(layer)))
        e[8:12] = bytes(group)
        self.cmd(e, bit=7, expect=None, retries=0)
        time.sleep(0.12)
        return True

    def set_key_simple(self, profile: int, slot: int, hid: int,
                       layer: int = 0, save: bool = True) -> bool:
        if hid < 0 or hid > 0xFFFFFFFF:
            raise ValueError("Invalid key code")
        if hid <= 0xFF:
            group = [0, 0, hid, 0]
        else:
            group = [(hid >> 24) & 0xFF, (hid >> 16) & 0xFF,
                     (hid >> 8) & 0xFF, hid & 0xFF]
        return self.set_key_group(profile, slot, group, layer, save)

    def set_matrix_bulk(self, profile: int, layer: int, matrix: bytes) -> None:
        """Write an entire 512-byte key matrix (10 chunks of up to 56 bytes)."""
        if len(matrix) != 512:
            raise ValueError("The full matrix must be 512 bytes")
        prof = max(0, min(3, int(profile)))
        lay = max(0, min(3, int(layer)))
        total_chunks = (len(matrix) + 55) // 56
        for chunk in range(total_chunks):
            piece = matrix[chunk * 56:min((chunk + 1) * 56, len(matrix))]
            header = bytes([10, prof, 255, chunk, len(piece),
                            int(chunk == total_chunks - 1), lay, 0])
            with self.lock:
                self._send(header + piece.ljust(56, b"\0"), 7)
            sleep_ms(12)
        sleep_ms(140)

    # ---------------------------------------------------------------- macros
    def get_macro(self, slot: int) -> dict[str, Any]:
        """Read a 256-byte macro slot (four 64-byte pages with command 0x8B)."""
        if slot < 0 or slot >= MACRO_SLOTS:
            raise ValueError("Macro slot out of range (0–49)")
        out = bytearray()
        for page in range(4):
            r = self.cmd([139, slot & 0xFF, page], expect=ANY_REPLY, retries=0)
            if len(r) < 64:
                raise HidError("Incomplete response while reading the macro")
            chunk = self._require_payload(r[:64], "macro slots")
            out += chunk
            if not any(chunk):
                break
        return decode_macro(out)

    def set_macro(self, slot: int, macro: dict[str, Any]) -> dict[str, Any]:
        """Write a 256-byte macro slot (up to five 56-byte pages with 0x0B)."""
        if slot < 0 or slot >= MACRO_SLOTS:
            raise ValueError("Macro slot out of range (0–49)")
        blob = encode_macro(macro)
        non_zero_pages = 0
        for page in range(5):
            if any(blob[page * 56:(page + 1) * 56]):
                non_zero_pages = page + 1
        pages = max(1, non_zero_pages)
        for page in range(pages):
            piece = blob[page * 56:(page + 1) * 56]
            header = bytes([11, slot & 0xFF, page, 56, int(page == pages - 1), 0, 0, 0])
            with self.lock:
                self._send(header + piece.ljust(56, b"\0"), 7)
            sleep_ms(16)
        sleep_ms(140)
        return self.get_macro(slot)

    # ---------------------------------------------------------------- system
    def reset(self) -> bool:
        self.cmd([1], bit=7, expect=None, retries=0, delay=0.05)
        time.sleep(2.0)
        return True

    # ----------------------------------------------------------------- status
    def status(self) -> dict[str, Any]:
        errors: list[str] = []
        result: dict[str, Any] = {
            "connected": True,
            "product": self.info.product.replace("X820UItra", "X820 Ultra").replace("UItra", "Ultra"),
            "productRaw": self.info.product,
            "vid": f"{self.info.vid:04x}",
            "pid": f"{self.info.pid:04x}",
            "path": self.info.path,
            "battery": None,
        }
        try:
            result["deviceId"], result["usbVersion"] = self.get_identity()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"USB identity/version: {exc}")
        try:
            result["rfVersion"] = self.get_rf_version()
        except Exception:  # noqa: BLE001
            # 0x80 is not answered over the 2.4G receiver; it is only
            # diagnostics, so it must not surface as a read failure.
            result["rfVersion"] = None
        try:
            result["oled"] = self.get_oled_version()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"OLED version: {exc}")
        try:
            result["profile"] = self.get_profile()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"profile: {exc}")
        try:
            result["reportRate"] = self.get_report_rate()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"report rate: {exc}")
        try:
            result["debounce"] = self.get_debounce()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"debounce: {exc}")
        try:
            result["battery"] = self.get_battery()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"battery: {exc}")
        try:
            result["light"] = self.get_light()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"luz: {exc}")
        try:
            result["sideLight"] = self.get_side_light()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"luz lateral: {exc}")
        try:
            result["kbOption"] = self.get_kb_option()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"opciones: {exc}")
        try:
            result["sleep"] = self.get_sleep()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"sleep: {exc}")
        if errors:
            result["errors"] = errors
        return result
