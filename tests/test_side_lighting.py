"""Model-specific side-strip capabilities; no real HID or capture."""
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from butler import core, server


def light(mode, speed=2):
    return {"mode": mode, "speed": speed, "brightness": 4, "option": 2,
            "rgb": 0x123456, "dazzle": False}


class SidePacketTests(unittest.TestCase):
    def keyboard(self):
        kb = core.Keyboard.__new__(core.Keyboard)
        kb.cmd = Mock()
        return kb

    def test_side_modes_match_model_specific_layout(self):
        expected = {
            "LightOff": 0, "LightAlwaysOn": 1, "LightBreath": 2,
            "LightNeon": 3, "LightWave": 4, "LightSnake": 5,
        }
        self.assertEqual(core.SIDE_LIGHT_INDEX, expected)
        self.assertEqual(set(core.SIDE_LIGHT_MODES), set(expected))
        for mode, idx in expected.items():
            with self.subTest(mode=mode), patch.object(core.time, "sleep"):
                kb = self.keyboard()
                kb.set_side_light(mode, brightness=3, speed=1, rgb=0x123456, option=2)
                packet = kb.cmd.call_args.args[0]
                self.assertEqual(packet[:4], bytes([0x08, idx, 1, 3]))
                self.assertEqual(packet[5:8], bytes([0x12, 0x34, 0x56]))
                kb.cmd.assert_called_once_with(packet, bit=8, expect=None, retries=0)
                encoded = kb._encode(packet, 8)
                self.assertEqual(sum(encoded[:9]) & 0xFF, 0xFF)

    def test_neon_flags_are_preserved(self):
        kb = self.keyboard()
        with patch.object(core.time, "sleep"):
            kb.set_side_light("LightNeon", dazzle=True, option=15)
        self.assertEqual(kb.cmd.call_args.args[0][4], 8)

    def test_numeric_ids_are_firmware_ids_not_list_positions(self):
        kb = self.keyboard()
        with patch.object(core.time, "sleep"):
            kb.set_side_light(5)
        self.assertEqual(kb.cmd.call_args.args[0][1], 5)
        for invalid in (6, 7, 8, 19, 20, 21, 22, 23, -1, "Unknown",
                        "LightMusicFollow2", "LightMusicFollow3", "LightScreenColor"):
            kb.cmd.reset_mock()
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                kb.set_side_light(invalid)
            kb.cmd.assert_not_called()

    def test_readback_preserves_sparse_mode_rgb_and_dazzle(self):
        for idx, mode in core.SIDE_LIGHT_READ_IDS.items():
            for flag in (0, 4, 8):
                with self.subTest(idx=idx, flag=flag):
                    parsed = core.Keyboard._parse_side_light(
                        bytes([0x88, idx, 3, 4, 0x20 | flag, 18, 52, 86, 0]))
                    self.assertEqual(parsed["mode"], mode)
                    self.assertEqual(parsed["modeIndex"], idx)
                    self.assertEqual(parsed["supported"], idx in core.SIDE_LIGHT_IDS)
                    self.assertEqual(parsed["speed"], 3)  # side speed is not inverted
                    self.assertEqual(parsed["rgb"], 0x123456)
                    self.assertEqual(parsed["option"], 2)
                    self.assertEqual(parsed["dazzle"], flag == (
                        0 if mode in ("LightMusicFollow2", "LightMusicFollow3") else 8))

    def test_short_and_unknown_readbacks_are_not_misidentified(self):
        for reply in (b"", b"\x88", bytes([0x88, 22, 2])):
            self.assertIsNone(core.Keyboard._parse_side_light(reply))
        parsed = core.Keyboard._parse_side_light(bytes([0x88, 6]) + bytes(7))
        self.assertEqual(parsed["mode"], "Mode 6")

    def test_dynamic_response_describes_the_wire_id(self):
        for mode, idx in core.SIDE_LIGHT_INDEX.items():
            self.assertEqual(server._side_light_from_body(mode, {}, 0)["modeIndex"], idx)

    def test_meta_exposes_only_supported_side_modes(self):
        handler = server.Handler.__new__(server.Handler)
        handler.path = "/api/meta"
        handler._json = Mock()
        handler.do_GET()
        meta = handler._json.call_args.args[0]
        from butler import __version__
        self.assertEqual(meta["version"], __version__)
        modes = {item["name"] for item in meta["sideLightModes"]}
        self.assertEqual(modes, set(core.SIDE_LIGHT_MODES))
        self.assertNotIn("LightMusicFollow2", modes)
        self.assertNotIn("LightScreenColor", modes)
        main = {item["name"] for item in meta["lightModes"]}
        self.assertIn("LightMusicFollow2", main)
        self.assertIn("LightScreenColor", main)


class SharedSourceTests(unittest.TestCase):
    def test_selection_uses_main_source_and_speed(self):
        cases = [
            ("LightAlwaysOn", None, 2),
            ("LightScreenColor", "screen", 1),
            ("LightMusicFollow2", "music", 1),
        ]
        for main, expected, speed in cases:
            with self.subTest(main=main):
                self.assertEqual(server._dynamic_selection(light(main, 1)),
                                 (expected, speed))
        self.assertEqual(server._dynamic_selection(light("LightMusicFollow2", "bad")),
                          ("music", 2))
        self.assertEqual(server._dynamic_selection(None), (None, 2))

    def test_restart_adoption_ignores_unsupported_side_mode(self):
        engine = SimpleNamespace(active=None, set_speed=Mock(), start=Mock())
        manager = SimpleNamespace(kb=None, lock=threading.RLock())
        with patch.object(server, "EFFECTS", engine), patch.object(server, "DEV", manager), \
                patch.object(server, "_adopt_retry_at", {}):
            result = server._adopt_dynamic_effect({
                "connected": True, "light": light("LightScreenColor", 1),
                "sideLight": light("LightMusicFollow2", 4)})
        self.assertEqual(result, "screen")
        engine.set_speed.assert_called_once_with(1)
        engine.start.assert_called_once_with("screen", None)

    def run_change(self, zone, mode, main="LightAlwaysOn", side="LightAlwaysOn"):
        keyboard = Mock()
        keyboard.get_light.return_value = light(main, 1)
        keyboard.get_side_light.return_value = light(side, 4)
        manager = server.DeviceManager()
        manager.kb = keyboard
        manager.last_status = {"connected": True, "light": light(main, 1),
                               "sideLight": light(side, 4)}
        engine = Mock()
        engine.active = "music"
        engine.suspended = False
        engine.suspend.side_effect = lambda: setattr(engine, "suspended", True)
        engine.stop.side_effect = lambda: setattr(engine, "active", None)
        def start(mode, info=None):
            engine.active = mode
            engine.suspended = False
        engine.start.side_effect = start
        engine.status.side_effect = lambda: {"mode": engine.active}
        handler = server.Handler.__new__(server.Handler)
        method = handler._set_light if zone == "light" else handler._set_side_light
        with patch.object(server, "DEV", manager), patch.object(server, "EFFECTS", engine), \
                patch.object(server.time, "sleep"):
            result = method(light(mode, 3))
        return result, engine, keyboard

    def test_side_sync_is_rejected_before_hid_or_engine_changes(self):
        manager = server.DeviceManager()
        manager.kb = Mock()
        engine = Mock()
        for mode in ("LightMusicFollow2", "LightMusicFollow3", "LightScreenColor"):
            with self.subTest(mode=mode):
                with patch.object(server, "DEV", manager), patch.object(server, "EFFECTS", engine):
                    with self.assertRaisesRegex(ValueError, "not supported"):
                        server.Handler.__new__(server.Handler)._set_side_light(light(mode))
        self.assertEqual(manager.kb.mock_calls, [])
        self.assertEqual(engine.mock_calls, [])

    def test_static_side_change_preserves_main_source(self):
        _, engine, _ = self.run_change("sideLight", "LightAlwaysOn",
                                       "LightMusicFollow2", "LightScreenColor")
        engine.start.assert_called_with("music", unittest.mock.ANY)
        engine.set_speed.assert_called_with(1)
        engine.stop.assert_not_called()

    def test_stored_side_music_cannot_override_main_screen_source(self):
        _, engine, _ = self.run_change("light", "LightScreenColor",
                                       "LightAlwaysOn", "LightMusicFollow2")
        engine.start.assert_called_with("screen", unittest.mock.ANY)
        engine.set_speed.assert_called_with(3)

    def test_last_dynamic_zone_becoming_static_stops_capture(self):
        _, engine, _ = self.run_change("light", "LightAlwaysOn",
                                       "LightMusicFollow2", "LightScreenColor")
        engine.stop.assert_called_once()
        engine.start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
