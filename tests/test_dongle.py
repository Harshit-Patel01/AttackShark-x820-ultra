"""2.4G dongle transport tests.

The dongle needs the handshake the official page uses (0xFE 0x40 to ready the
keyboard channel, 0xF7 readiness polls) before every keyboard report. These
tests exercise it with a fake HID device so no hardware is touched.
"""
import threading
import unittest
from unittest.mock import patch

from butler import core
from butler.core import (DONGLE_CMD_POKE, DONGLE_CMD_STATUS, DONGLE_POKE_ARG,
                         Keyboard)
from butler.hidwin import HidDeviceInfo


def _info(pid, path=r"\\?\HID#VID_3151&PID_5052&MI_02#7&1&0&0000#"
                     r"{4d1e55b2-f16f-11cf-88cb-001111000030}"):
    return HidDeviceInfo(path=path, vid=0x3151, pid=pid, version=0x0100,
                         product="X820 Ultra", manufacturer="Attack Shark",
                         usage=2, usage_page=0xFFFF,
                         input_len=0, output_len=0, feature_len=65)


class FakeDevice:
    """Returns the status report after a 0xF7 send, payload otherwise."""

    def __init__(self, status, payload=None):
        self.status = status
        self.payload = bytes([135]) + bytes(63) if payload is None else payload
        self.sent: list[bytes] = []
        self._last = b""

    def set_feature(self, data, length=65):
        self._last = bytes(data)[:1]
        self.sent.append(bytes(data))

    def get_feature(self, length=65):
        if self._last[:1] == bytes([DONGLE_CMD_STATUS]):
            self._last = b""
            return self.status
        return self.payload


# canRead in byte 0, canSend in byte 5.
READY = bytes([1, 0, 0, 0, 0, 1]) + bytes(58)
NOT_READY = bytes(64)


def _keyboard(pid, dev):
    kb = Keyboard.__new__(Keyboard)
    kb.info = _info(pid)
    kb.dev = dev
    kb.lock = threading.RLock()
    kb._last_io = 0.0
    kb.dongle = pid in core.DONGLE_PIDS
    kb._dongle_on = None
    return kb


def _first_bytes(reports, value):
    return [r for r in reports if r[:1] == bytes([value])]


class DongleTransportTests(unittest.TestCase):
    def test_wired_path_skips_the_dongle_handshake(self):
        dev = FakeDevice(READY)
        kb = _keyboard(0x5056, dev)
        with patch("butler.core.sleep_ms"):
            reply = kb.cmd([135], expect=135, retries=0, delay=0)
        self.assertEqual(reply[0], 135)
        self.assertIsNone(kb._dongle_on)
        for value in (DONGLE_CMD_POKE, DONGLE_CMD_STATUS):
            self.assertEqual(_first_bytes(dev.sent, value), [])

    def test_dongle_pokes_the_keyboard_channel_before_a_write(self):
        dev = FakeDevice(READY)
        kb = _keyboard(0x5052, dev)
        with patch("butler.core.sleep_ms"):
            reply = kb.cmd([135], expect=135, retries=0, delay=0)
        self.assertTrue(kb._dongle_on)
        self.assertEqual(reply[0], 135)
        pokes = _first_bytes(dev.sent, DONGLE_CMD_POKE)
        self.assertTrue(pokes)
        self.assertEqual(pokes[0][1], DONGLE_POKE_ARG)
        self.assertTrue(_first_bytes(dev.sent, DONGLE_CMD_STATUS))

    def test_dongle_without_the_control_protocol_falls_back(self):
        dev = FakeDevice(NOT_READY, payload=bytes([135]) + bytes(63))
        kb = _keyboard(0x5052, dev)
        with patch("butler.core.sleep_ms"):
            reply = kb.cmd([135], expect=135, retries=0, delay=0)
        self.assertFalse(kb._dongle_on)
        self.assertEqual(reply[0], 135)
        # Only the single probe poke goes out; the command itself is raw.
        self.assertEqual(len(_first_bytes(dev.sent, DONGLE_CMD_POKE)), 1)

    def test_probe_runs_once_per_connection(self):
        dev = FakeDevice(READY)
        kb = _keyboard(0x5052, dev)
        with patch("butler.core.sleep_ms"):
            kb.cmd([135], expect=135, retries=0, delay=0)
            probe_batches = len(_first_bytes(dev.sent, DONGLE_CMD_STATUS))
            kb.cmd([135], expect=135, retries=0, delay=0)
        # A second command re-checks readiness but must not re-run the probe
        # (which polls three times).
        self.assertGreater(len(_first_bytes(dev.sent, DONGLE_CMD_STATUS)), probe_batches)

    def test_find_keyboard_prefers_the_mi_02_vendor_collection(self):
        from butler import hidwin
        other = _info(0x5052, path=r"\\?\HID#VID_3151&PID_5052&MI_00#a")
        lighting = _info(0x5052, path=r"\\?\HID#VID_3151&PID_5052&MI_02#b")
        with patch("butler.hidwin.enumerate_hid", return_value=iter([other, lighting])):
            self.assertEqual(hidwin.find_keyboard().path, lighting.path)

    def test_find_keyboard_retries_until_the_dongle_appears(self):
        from butler import hidwin
        device = _info(0x5052, path=r"\\?\HID#VID_3151&PID_5052&MI_02#b")
        calls = {"n": 0}

        def enumeration():
            calls["n"] += 1
            return iter([]) if calls["n"] == 1 else iter([device])

        with patch("butler.hidwin.enumerate_hid", side_effect=enumeration), \
                patch("butler.hidwin.sleep_ms"):
            found = hidwin.find_keyboard()
        self.assertEqual(found.path, device.path)
        self.assertEqual(calls["n"], 2)


if __name__ == "__main__":
    unittest.main()
