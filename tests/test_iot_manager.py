import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from butler import iot_manager
from butler.core import HidError
from butler.iot_manager import (IotManager, Reply, first_message, parse_fields,
                                parse_session)
from butler.server import Handler, dynamic_light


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


def _frame(payload: bytes) -> bytes:
    return b"\x00" + len(payload).to_bytes(4, "big") + payload


class IotMessageTests(unittest.TestCase):
    def test_first_message_skips_trailers_and_prefixes(self):
        payload = b"\x08\x07"
        self.assertEqual(first_message(_frame(payload) + b"\x80\x00\x00\x00\x00"), payload)

    def test_parse_session_from_nested_client_info(self):
        session = "cfd0e5c3-b863-4d03-afd4-351d92a32694"
        nested = _field_int(1, 11) + _field_bytes(2, session.encode())
        self.assertEqual(parse_session(_field_bytes(1, nested)), session)

    def test_parse_fields_reads_strings_and_varints(self):
        fields = parse_fields(_field_int(1, 7) + _field_bytes(2, b"OK"))
        self.assertEqual(fields[0], (1, 7))
        self.assertEqual(fields[1], (2, b"OK"))

    def test_device_type_marks_dongles(self):
        self.assertEqual(IotManager._device_type(0x5056), 0)
        self.assertEqual(IotManager._device_type(0x5002), 0)
        self.assertEqual(IotManager._device_type(0x5052), 1)
        self.assertEqual(IotManager._device_type(0x5006), 1)

    def test_primary_prefers_the_wired_path(self):
        wired = (r"\\?\HID#VID_3151&PID_5056&MI_02#a", 0x5056)
        dongle = (r"\\?\HID#VID_3151&PID_5052&MI_02#b", 0x5052)
        self.assertEqual(IotManager._primary([dongle, wired]), wired)
        self.assertEqual(IotManager._primary([dongle]), dongle)
        self.assertIsNone(IotManager._primary([]))

    def test_canonical_path_matches_the_official_casing(self):
        raw = r"\\?\hid#vid_3151&pid_5052&mi_02#7&1209a3e3&0&0000#{4d1e55b2-f16f-11cf-88cb-001111000030}"
        expected = r"\\?\HID#VID_3151&PID_5052&MI_02#7&1209a3e3&0&0000#{4d1e55b2-f16f-11cf-88cb-001111000030}"
        self.assertEqual(iot_manager._canonical_path(raw), expected)

    def test_canonical_path_leaves_unknown_paths_alone(self):
        self.assertEqual(iot_manager._canonical_path("nonsense"), "nonsense")

    def test_mode_lookup_for_dynamic_effects(self):
        self.assertEqual(iot_manager.PER_MODE["screen"], (1, 1))
        self.assertEqual(iot_manager.PER_MODE["music"], (0, 0))
        self.assertEqual(iot_manager.DYNAMIC_MODES["LightMusicFollow2"][0], "music")
        self.assertEqual(iot_manager.DYNAMIC_MODES["LightMusicFollow3"][0], "music")


class ReplyTests(unittest.TestCase):
    def _chunked(self, payload: bytes) -> bytes:
        frame = _frame(payload)
        return (f"{len(frame):x}\r\n".encode() + frame + b"\r\n0\r\n\r\n")

    def test_success_is_read_through_http_chunking(self):
        reply = Reply(b"HTTP/1.1 200 OK\r\n\r\n", self._chunked(b"\x08\x01\x12\x02OK"))
        self.assertTrue(reply.success)
        self.assertEqual(reply.message, "OK")

    def test_application_error_is_not_reported_as_success(self):
        message = b"Device not found."
        payload = b"\x12" + bytes([len(message)]) + message
        reply = Reply(b"HTTP/1.1 200 OK\r\n\r\n", self._chunked(payload))
        self.assertFalse(reply.success)
        self.assertIn("Device not found", reply.message)

    def test_failure_with_success_bit_zero(self):
        reply = Reply(b"HTTP/1.1 200 OK\r\n\r\n", self._chunked(b"\x08\x00"))
        self.assertFalse(reply.success)


class DynamicLightPauseTests(unittest.TestCase):
    def test_pauses_and_resumes_the_previous_stream(self):
        fake = Mock(active="screen")
        with patch("butler.server.IOT", fake):
            with dynamic_light(resume=True):
                pass
        fake.suspend.assert_called_once()
        fake.stop.assert_not_called()
        fake.start.assert_called_once_with("screen", None)

    def test_does_not_touch_iot_manager_when_idle(self):
        fake = Mock(active=None)
        with patch("butler.server.IOT", fake):
            with dynamic_light("music"):
                pass
        fake.suspend.assert_not_called()
        fake.stop.assert_not_called()
        fake.start.assert_called_once_with("music", None)

    def test_resume_keeps_the_previous_stream_for_other_edits(self):
        fake = Mock(active="music")
        with patch("butler.server.IOT", fake):
            with dynamic_light(resume=True):
                pass
        fake.suspend.assert_called_once()
        fake.start.assert_called_once_with("music", None)

    def test_suspend_keeps_session_open_while_clearing_active(self):
        bridge = IotManager()
        bridge._session = "sess-1"
        bridge._monitor = Mock(ended=False)
        bridge._active = "music"
        bridge._attached = [(r"\\?\HID#VID_3151&PID_5052&MI_02#a", 0x5052)]
        with patch.object(bridge, "_rpc", return_value=Reply(b"HTTP/1.1 200 OK\r\n\r\n", b"")):
            bridge.suspend()
        self.assertIsNone(bridge.active)
        self.assertEqual(bridge._session, "sess-1")
        self.assertEqual(bridge._attached, [])


class SetLightTests(unittest.TestCase):
    def _manager(self):
        keyboard = Mock()
        keyboard.set_light.return_value = True
        keyboard.get_light.return_value = {"mode": "LightScreenColor", "label": "Screen color",
                                           "brightness": 4, "speed": 2, "rgb": 0xFFFFFF,
                                           "dazzle": False, "option": 0, "raw": "15"}
        manager = Mock()
        manager.call.side_effect = lambda fn, write=False: fn(keyboard)
        return manager, keyboard

    def _apply(self, body, iot):
        manager, keyboard = self._manager()
        with patch("butler.server.DEV", manager), patch("butler.server.IOT", iot):
            result = Handler.__new__(Handler)._set_light(body)
        return result, manager, keyboard

    def test_screen_color_starts_the_bridge(self):
        iot = Mock(active=None, status=Mock(return_value={"available": True}))
        result, _, keyboard = self._apply(
            {"mode": "LightScreenColor", "brightness": 4, "speed": 2, "rgb": 0xFFFFFF}, iot)
        iot.start.assert_called_once()
        self.assertEqual(iot.start.call_args.args[0], "screen")
        self.assertTrue(result["iotManager"]["available"])

    def test_static_effect_leaves_the_bridge_alone(self):
        iot = Mock(active=None, status=Mock(return_value={"available": True}))
        self._apply({"mode": "LightWave", "brightness": 4, "speed": 2,
                     "rgb": 0xFFFFFF}, iot)
        iot.start.assert_not_called()

    def test_static_effect_stops_a_running_stream(self):
        iot = Mock(active="music", status=Mock(return_value={"available": True}))
        self._apply({"mode": "LightWave", "brightness": 4, "speed": 2,
                     "rgb": 0xFFFFFF}, iot)
        iot.stop.assert_called_once()
        iot.start.assert_not_called()

    def test_side_light_music_starts_the_bridge(self):
        iot = Mock(active=None, status=Mock(return_value={"available": True}))
        manager, keyboard = self._manager()
        keyboard.set_side_light.return_value = True
        keyboard.get_side_light.return_value = {"mode": "LightMusicFollow2", "label": "Music flow"}
        with patch("butler.server.DEV", manager), patch("butler.server.IOT", iot):
            result = Handler.__new__(Handler)._set_side_light(
                {"mode": "LightMusicFollow2", "brightness": 4, "speed": 2, "rgb": 0xFFFFFF})
        iot.start.assert_called_once()
        self.assertEqual(iot.start.call_args.args[0], "music")
        self.assertTrue(result["iotManager"]["available"])

    def test_side_light_music_skips_the_readback(self):
        iot = Mock(active=None, status=Mock(return_value={"available": True}))
        manager, keyboard = self._manager()
        keyboard.set_side_light.return_value = True
        with patch("butler.server.DEV", manager), patch("butler.server.IOT", iot):
            result = Handler.__new__(Handler)._set_side_light(
                {"mode": "LightMusicFollow2", "brightness": 3, "speed": 1, "rgb": 0x112233})
        keyboard.get_side_light.assert_not_called()
        self.assertEqual(result["sideLight"]["mode"], "LightMusicFollow2")
        self.assertEqual(result["sideLight"]["brightness"], 3)
        self.assertEqual(result["sideLight"]["rgb"], 0x112233)

    def test_readback_failure_reports_the_written_values(self):
        iot = Mock(active=None, status=Mock(return_value={"available": True}))
        manager, keyboard = self._manager()
        keyboard.get_light.side_effect = HidError("no answer")
        with patch("butler.server.DEV", manager), patch("butler.server.IOT", iot), \
                patch("butler.server.time.sleep"):
            result = Handler.__new__(Handler)._set_light(
                {"mode": "LightWave", "brightness": 4, "speed": 2, "rgb": 0x00FF00})
        self.assertTrue(result["ok"])
        self.assertEqual(result["light"]["mode"], "LightWave")
        self.assertEqual(result["light"]["rgb"], 0x00FF00)


class IotStartTests(unittest.TestCase):
    def test_start_tolerates_a_control_feature_failure(self):
        bridge = IotManager()
        bridge._session = "sess"
        bridge._monitor = Mock(ended=False)
        path = r"\\?\HID#VID_3151&PID_5052&MI_02#a"
        failure = Reply(b"HTTP/1.1 200 OK\r\n\r\n",
                        _frame(_field_int(1, 0)
                               + _field_bytes(2, b"Failed to connect to Rhythm: transport error")))
        attached = Reply(b"HTTP/1.1 200 OK\r\n\r\n", _frame(_field_int(1, 1)))
        with patch.object(bridge, "_ensure_session", return_value="sess"), \
                patch.object(bridge, "_device_targets", return_value=[(path, 0x5052)]), \
                patch.object(bridge, "_add_filter"), \
                patch.object(bridge, "ensure_service") as ensure, \
                patch.object(bridge, "_control_feature", return_value=failure), \
                patch.object(bridge, "_attach", return_value=(attached, path)), \
                patch.object(bridge, "_start_watchdog"), \
                patch("butler.iot_manager.time.sleep"):
            status = bridge.start("music")
        self.assertEqual(status["active"], "music")
        self.assertIn("transport error", bridge.status()["error"])
        ensure.assert_called_once_with(iot_manager.SERVICE_RHYTHM)


class ServiceTests(unittest.TestCase):
    def test_snapshot_reports_every_worker_port(self):
        with patch("butler.iot_manager.find_manager", return_value=Path("x")), \
                patch("butler.iot_manager.port_open", return_value=False):
            snapshot = iot_manager.services_snapshot(ttl=0)
        self.assertTrue(snapshot["installed"])
        self.assertEqual(snapshot["services"]["rhythm_service"]["port"], 3839)
        self.assertEqual(snapshot["services"]["screen_capture_service"]["port"], 3840)
        self.assertEqual(sorted(iot_manager.missing_services(snapshot)),
                         sorted(snapshot["services"]))

    def test_ensure_service_skips_a_running_worker(self):
        bridge = IotManager()
        with patch("butler.iot_manager.port_open", return_value=True), \
                patch.object(bridge, "_control_service") as control:
            self.assertTrue(bridge.ensure_service(iot_manager.SERVICE_RHYTHM))
        control.assert_not_called()

    def test_ensure_service_starts_a_missing_worker(self):
        bridge = IotManager()
        ports = {iot_manager.MANAGER_PORT: True, 3839: False}
        ok = Reply(b"HTTP/1.1 200 OK\r\n\r\n", _frame(_field_int(1, 1)))

        def control_service(session, service=None, start=True, process_id=None):
            ports[3839] = True
            return ok

        with patch("butler.iot_manager.port_open",
                   side_effect=lambda port, *a, **k: ports.get(port, False)), \
                patch.object(bridge, "_ensure_session", return_value="s"), \
                patch.object(bridge, "_control_service", side_effect=control_service) as control:
            self.assertTrue(bridge.ensure_service(iot_manager.SERVICE_RHYTHM))
        self.assertEqual(control.call_args.kwargs.get("service"), iot_manager.SERVICE_RHYTHM)

    def test_ensure_service_starts_the_manager_when_down(self):
        bridge = IotManager()
        ports = {}
        ok = Reply(b"HTTP/1.1 200 OK\r\n\r\n", _frame(_field_int(1, 1)))
        screen = iot_manager.SERVICE_PORTS[iot_manager.SERVICE_SCREEN_CAPTURE]

        def start_manager(*args, **kwargs):
            ports[iot_manager.MANAGER_PORT] = True
            return True

        def control_service(session, service=None, start=True, process_id=None):
            ports[screen] = True
            return ok

        with patch("butler.iot_manager.port_open",
                   side_effect=lambda port, *a, **k: ports.get(port, False)), \
                patch("butler.iot_manager.start_manager", side_effect=start_manager) as manager, \
                patch.object(bridge, "_ensure_session", return_value="s"), \
                patch.object(bridge, "_control_service", side_effect=control_service):
            self.assertTrue(bridge.ensure_service(iot_manager.SERVICE_SCREEN_CAPTURE))
        manager.assert_called_once()

    def test_ensure_service_reports_when_the_manager_is_absent(self):
        bridge = IotManager()
        with patch("butler.iot_manager.port_open", return_value=False), \
                patch("butler.iot_manager.start_manager", return_value=False):
            self.assertFalse(bridge.ensure_service(iot_manager.SERVICE_RHYTHM))
        self.assertIn("not installed", bridge.status()["error"])

    def test_ensure_service_restarts_a_stale_manager(self):
        bridge = IotManager()
        ports = {iot_manager.MANAGER_PORT: True, 3839: False}
        ok = Reply(b"HTTP/1.1 200 OK\r\n\r\n", _frame(_field_int(1, 0)))

        def restart_manager(*args, **kwargs):
            ports[3839] = True
            return True

        with patch("butler.iot_manager.port_open",
                   side_effect=lambda port, *a, **k: ports.get(port, False)), \
                patch("butler.iot_manager._wait_port",
                      side_effect=lambda port, timeout: ports.get(port, False)), \
                patch("butler.iot_manager.restart_manager", side_effect=restart_manager) as restart, \
                patch.object(bridge, "_ensure_session", return_value="s"), \
                patch.object(bridge, "_close_monitor"), \
                patch.object(bridge, "_control_service", return_value=ok):
            self.assertTrue(bridge.ensure_service(iot_manager.SERVICE_RHYTHM))
        restart.assert_called_once()

    def test_restart_manager_kills_workers_then_starts(self):
        with patch("butler.iot_manager._taskkill") as kill, \
                patch("butler.iot_manager.start_manager", return_value=True) as start, \
                patch("butler.iot_manager.time.sleep"):
            self.assertTrue(iot_manager.restart_manager())
        killed = {call.args[0] for call in kill.call_args_list}
        self.assertIn("iot_manager_rs.exe", killed)
        self.assertIn("rhythm_service.exe", killed)
        start.assert_called_once()


if __name__ == "__main__":
    unittest.main()