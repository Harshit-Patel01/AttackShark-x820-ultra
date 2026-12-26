import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from butler.core import HidError, Keyboard
from butler.server import (DeviceManager, Handler, _port_in_use, _probe_harmony,
                           _read_after_write)


class ReliabilityTests(unittest.TestCase):
    def test_music_dazzle_uses_zero_not_eight(self):
        for mode in (20, 22):
            for low, expected in ((0, True), (4, False)):
                response = bytes([135, mode, 4, 4, low, 20, 30, 40, 0])
                self.assertEqual(Keyboard._parse_light(response)["dazzle"], expected)
        for low, expected in ((0, True), (4, False)):
            response = bytes([136, 22, 1, 4, low, 20, 30, 40, 0])
            self.assertEqual(Keyboard._parse_side_light(response)["dazzle"], expected)

    def test_read_reconnects_once(self):
        manager = DeviceManager()
        first, second = Mock(), Mock()
        manager.kb = first
        first.read.side_effect = HidError("disconnected")
        second.read.return_value = 42
        with patch("butler.server.Keyboard", return_value=second) as connect, \
                patch("butler.server.find_keyboard", return_value=object()):
            self.assertEqual(manager.call(lambda kb: kb.read()), 42)
        first.read.assert_called_once()
        second.read.assert_called_once()
        connect.assert_called_once()

    def test_write_failure_is_not_replayed(self):
        manager = DeviceManager()
        keyboard = Mock()
        manager.kb = keyboard
        keyboard.write.side_effect = HidError("lost response")
        with patch("butler.server.Keyboard") as connect:
            with self.assertRaisesRegex(HidError, "may already have been applied"):
                manager.call(lambda kb: kb.write(), write=True)
        keyboard.write.assert_called_once()
        connect.assert_not_called()
        self.assertIsNone(manager.kb)

    def test_failed_readback_reports_uncertain_result(self):
        with patch("butler.server.DEV") as manager:
            manager.call.side_effect = HidError("no response")
            with self.assertRaisesRegex(HidError, "could not be verified"):
                _read_after_write(lambda kb: kb.get_light())
            self.assertEqual(manager.call.call_count, 3)

    def test_invalid_command_response_is_rejected(self):
        keyboard = Keyboard.__new__(Keyboard)
        keyboard.lock = threading.RLock()
        keyboard._send = Mock()
        keyboard._read = Mock(return_value=bytes([0] * 64))
        with patch("butler.core.sleep_ms"):
            with self.assertRaisesRegex(HidError, "Unexpected keyboard response"):
                keyboard.cmd([143], expect=143)
        self.assertEqual(keyboard._send.call_count, 3)

    def test_matrix_accepts_raw_data_without_command_echo(self):
        keyboard = Keyboard.__new__(Keyboard)
        keyboard.cmd = Mock(side_effect=[bytes([i]) * 64 for i in range(8)])
        result = keyboard.get_matrix()
        self.assertEqual(result, b"".join(bytes([i]) * 64 for i in range(8)))
        self.assertEqual(keyboard.cmd.call_count, 8)

    def test_short_matrix_response_fails(self):
        keyboard = Keyboard.__new__(Keyboard)
        keyboard.cmd = Mock(return_value=bytes([138]))
        with self.assertRaisesRegex(HidError, "Incomplete response"):
            keyboard.get_matrix()

    def test_status_reads_identity_once(self):
        keyboard = Keyboard.__new__(Keyboard)
        keyboard.info = SimpleNamespace(product="X820UItra", vid=0x3151,
                                        pid=0x5002, path="test")
        response = bytearray(64)
        response[0] = 143
        response[1] = 1
        response[7] = 2
        keyboard.cmd = Mock(return_value=bytes(response))
        for name in ("get_rf_version", "get_oled_version", "get_profile",
                     "get_report_rate", "get_debounce", "get_light",
                     "get_side_light", "get_kb_option", "get_sleep", "get_battery"):
            setattr(keyboard, name, Mock(return_value=None))
        status = keyboard.status()
        self.assertEqual((status["deviceId"], status["usbVersion"]), (1, 2))
        keyboard.cmd.assert_called_once_with([143], expect=143, retries=3)

    def test_missing_current_settings_are_not_overwritten(self):
        keyboard = Keyboard.__new__(Keyboard)
        keyboard.cmd = Mock()
        keyboard.get_sleep = Mock(return_value=None)
        keyboard.get_kb_option = Mock(return_value=None)
        with self.assertRaises(HidError):
            keyboard.set_sleep(bt=60)
        with self.assertRaises(HidError):
            keyboard.set_os_mode("win")
        keyboard.cmd.assert_not_called()

    def test_color_packets_match_driver_and_preserve_payload(self):
        keyboard = Keyboard.__new__(Keyboard)
        keyboard.lock = threading.RLock()
        keyboard._send = Mock()
        data = bytes(i % 256 for i in range(384))
        with patch("butler.core.sleep_ms"):
            keyboard.set_key_colors(data)
        packets = [call.args[0] for call in keyboard._send.call_args_list]
        self.assertEqual(len(packets), 7)
        self.assertEqual(packets[-1][:8], bytes([12, 0, 255, 6, 42, 1, 0, 0]))
        self.assertEqual(b"".join(packet[8:8 + packet[4]] for packet in packets), data[:378])

    def test_colors_changed_externally_are_not_overwritten(self):
        import base64
        from butler.server import _colour_map
        original = bytes(384)
        changed = bytearray(original)
        changed[0] = 255
        # The device map differs from the client copy on a slot that the layout
        # translation keeps 1:1 (slot 1), so the mismatch must be detected.
        device = bytearray(original)
        device[3] = 255
        keyboard = Mock()
        keyboard.get_key_colors.return_value = _colour_map(bytes(device), False)
        manager = DeviceManager()
        manager.kb = keyboard
        body = {"original": base64.b64encode(original).decode(),
                "data": base64.b64encode(changed).decode()}
        with patch("butler.server.DEV", manager):
            with self.assertRaisesRegex(ValueError, "colors changed"):
                Handler.__new__(Handler)._set_key_colors(body)
        keyboard.set_key_colors.assert_not_called()

    def test_color_write_reads_back_before_activating(self):
        import base64
        from butler.server import _colour_map
        original = bytes(384)
        edited = bytearray(original)
        edited[:3] = bytes([10, 20, 30])
        # The device stores the map in its own order: the handler translates.
        device = _colour_map(bytes(edited), False)
        keyboard = Mock()
        keyboard.get_key_colors.side_effect = [original, device]
        keyboard.get_light.side_effect = [
            {"mode": "LightWave", "brightness": 4, "speed": 2},
            {"mode": "LightUserPicture", "brightness": 4, "speed": 2},
        ]
        manager = DeviceManager()
        manager.kb = keyboard
        body = {"original": base64.b64encode(original).decode(),
                "data": base64.b64encode(edited).decode()}
        with patch("butler.server.DEV", manager):
            result = Handler.__new__(Handler)._set_key_colors(body)
        self.assertTrue(result["ok"])
        expected = _colour_map(bytes(edited), False)
        keyboard.set_key_colors.assert_called_once_with(expected)
        self.assertLess(keyboard.mock_calls.index(unittest.mock.call.set_key_colors(expected)),
                        keyboard.mock_calls.index(unittest.mock.call.set_light("LightUserPicture", brightness=4, speed=2, option=0)))


class PortProbeTests(unittest.TestCase):
    def test_second_launch_reopens_the_window(self):
        from butler import server
        with patch.object(server, "_port_in_use", return_value=True), \
                patch.object(server, "_probe_harmony", return_value=(True, 1234)), \
                patch.object(server, "open_ui") as ui:
            self.assertEqual(server.main(["--port", "8737"]), 0)
        ui.assert_called_once()

    def test_detects_an_in_use_port(self):
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            self.assertTrue(_port_in_use("127.0.0.1", port))
        self.assertFalse(_port_in_use("127.0.0.1", port))

    def test_probe_identifies_a_running_harmony(self):
        from http.server import ThreadingHTTPServer
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            self.assertEqual(_probe_harmony("127.0.0.1", port), (True, os.getpid()))
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)

    def test_probe_accepts_a_legacy_ping(self):
        import json
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Legacy(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"ok": True}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):  # noqa: D401
                pass

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Legacy)
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            self.assertEqual(_probe_harmony("127.0.0.1", port), (True, None))
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)

    def test_probe_rejects_a_foreign_server(self):
        import json
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Foreign(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"hello": True}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):  # noqa: D401
                pass

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Foreign)
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            self.assertEqual(_probe_harmony("127.0.0.1", port), (False, None))
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
