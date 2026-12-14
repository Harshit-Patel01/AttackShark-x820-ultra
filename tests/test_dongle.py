"""2.4G dongle transport tests.

The dongle needs the official handshake (0xF6 select, 0xF7 readiness, 0xFC
notice read) before every keyboard report. These tests exercise it with a fake
HID device so no hardware is touched.
"""
import threading
import unittest
from unittest.mock import patch

from butler import core
from butler.core import (DONGLE_CMD_NOTICE_READ, DONGLE_CMD_SELECT,
                         DONGLE_CMD_STATUS, DONGLE_SELECT_KEYBOARD, Keyboard)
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
    kb._dongle_channel = None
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
        for value in (DONGLE_CMD_SELECT, DONGLE_CMD_STATUS, DONGLE_CMD_NOTICE_READ):
            self.assertEqual(_first_bytes(dev.sent, value), [])

    def test_dongle_selects_the_keyboard_and_notices_the_read(self):
        dev = FakeDevice(READY)
        kb = _keyboard(0x5052, dev)
        with patch("butler.core.sleep_ms"):
            reply = kb.cmd([135], expect=135, retries=0, delay=0)
        self.assertTrue(kb._dongle_on)
        self.assertEqual(reply[0], 135)
        selects = _first_bytes(dev.sent, DONGLE_CMD_SELECT)
        self.assertTrue(selects)
        self.assertEqual(selects[0][1], DONGLE_SELECT_KEYBOARD)
        self.assertTrue(_first_bytes(dev.sent, DONGLE_CMD_STATUS))
        self.assertTrue(_first_bytes(dev.sent, DONGLE_CMD_NOTICE_READ))

    def test_dongle_without_the_control_protocol_falls_back(self):
        dev = FakeDevice(NOT_READY, payload=bytes([135]) + bytes(63))
        kb = _keyboard(0x5052, dev)
        with patch("butler.core.sleep_ms"):
            reply = kb.cmd([135], expect=135, retries=0, delay=0)
        self.assertFalse(kb._dongle_on)
        self.assertEqual(reply[0], 135)
        self.assertEqual(_first_bytes(dev.sent, DONGLE_CMD_NOTICE_READ), [])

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


if __name__ == "__main__":
    unittest.main()
