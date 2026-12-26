"""2.4G dongle transport tests.

The dongle needs the handshake the official page uses (0xFE 0x40 to ready the
keyboard channel, 0xF7 readiness polls) before every keyboard report. These
tests exercise it with a fake HID device so no hardware is touched.
"""
import threading
import unittest
from unittest.mock import Mock, patch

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


class BatteryTests(unittest.TestCase):
    def test_wired_battery_does_not_touch_hid(self):
        for pid in (0x5056, 0x5002):
            dev = FakeDevice(READY)
            self.assertIsNone(_keyboard(pid, dev).get_battery())
            self.assertEqual(dev.sent, [])

    def test_receiver_battery_boundaries_and_raw_query(self):
        for pid in core.DONGLE_PIDS:
            for level in (1, 53, 100):
                with self.subTest(pid=pid, level=level):
                    dev = FakeDevice(bytes([0, level, 0, 0, 0, 1]) + bytes(58))
                    kb = _keyboard(pid, dev)
                    kb._dongle_on = True
                    with patch("butler.core.sleep_ms"):
                        self.assertEqual(kb.get_battery(), level)
                    self.assertEqual(dev.sent, [bytes([DONGLE_CMD_STATUS]) + bytes(63)])

    def test_battery_probes_only_once(self):
        kb = _keyboard(0x5052, FakeDevice(bytes([1, 83, 0, 0, 0, 1]) + bytes(58)))
        with patch("butler.core.sleep_ms"), \
                patch.object(kb, "_dongle_probe", return_value=True) as probe:
            self.assertEqual(kb.get_battery(), 83)
            self.assertEqual(kb.get_battery(), 83)
        probe.assert_called_once()

    def test_unsupported_receiver_has_no_battery(self):
        kb = _keyboard(0x5052, FakeDevice(NOT_READY))
        with patch("butler.core.sleep_ms"):
            self.assertIsNone(kb.get_battery())
        self.assertFalse(kb._dongle_on)

    def test_battery_rejects_missing_invalid_and_stale_replies(self):
        replies = [b"", bytes([0, 53]), bytes(64),
                   bytes([0, 101, 0, 0, 0, 1]) + bytes(58),
                   bytes([0, 255, 0, 0, 0, 1]) + bytes(58),
                   bytes([0x84, 1, 0, 0, 0, 1]) + bytes(58),
                   bytes([0, 53, 0, 0, 0, 7]) + bytes(58)]
        for reply in replies:
            with self.subTest(reply=reply):
                kb = _keyboard(0x5052, FakeDevice(reply))
                kb._dongle_on = True
                with patch("butler.core.sleep_ms"):
                    self.assertIsNone(kb.get_battery())

    def test_status_keeps_other_values_when_battery_io_fails(self):
        kb = _keyboard(0x5052, FakeDevice(READY))
        for name in ("get_rf_version", "get_oled_version", "get_profile",
                     "get_report_rate", "get_debounce", "get_light",
                     "get_side_light", "get_kb_option", "get_sleep"):
            setattr(kb, name, Mock(return_value=None))
        kb.get_identity = Mock(return_value=(3461, 124))
        kb.get_battery = Mock(return_value=53)
        self.assertEqual(kb.status()["battery"], 53)
        kb.get_battery.side_effect = core.HidError("test battery failure")
        status = kb.status()
        self.assertIsNone(status["battery"])
        self.assertTrue(status["connected"])
        self.assertEqual(status["deviceId"], 3461)
        self.assertIn("battery: test battery failure", status["errors"])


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
