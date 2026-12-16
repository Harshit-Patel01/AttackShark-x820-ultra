"""The lighting form must not repaint the keyboard when only the effect changes.

`keepColor` (sent by the Lighting tab for an effect, dazzle, brightness or speed
change) makes the server reuse the colour the keyboard already reports, so
picking a preset no longer overwrites the user's configured colour with whatever
the colour picker happens to show. An explicit colour change sends the form value.
"""
import unittest
from unittest.mock import Mock, patch

from butler.core import Keyboard
from butler.server import DeviceManager, Handler


def _light(rgb, mode="LightWave"):
    return {
        "mode": mode, "label": mode, "modeIndex": 4, "brightness": 3,
        "speed": 2, "option": 0, "rgb": rgb, "dazzle": False, "raw": "",
    }


class LightColorTests(unittest.TestCase):
    def _manager(self, keyboard):
        manager = DeviceManager()
        manager.kb = keyboard
        return manager

    def _keyboard(self, rgb):
        keyboard = Mock()
        keyboard.dongle = False
        keyboard.get_light.return_value = _light(rgb)
        keyboard.get_side_light.return_value = _light(rgb, "LightSnake")
        keyboard.set_light.return_value = True
        keyboard.set_side_light.return_value = True
        return keyboard

    def test_picking_an_effect_keeps_the_keyboard_colour(self):
        keyboard = self._keyboard(0x112233)
        body = {"mode": "LightBreath", "brightness": 2, "speed": 1,
                "rgb": 0xFF0000, "dazzle": False, "option": 0, "keepColor": True}
        with patch("butler.server.DEV", self._manager(keyboard)):
            result = Handler.__new__(Handler)._set_light(body)

        sent = keyboard.set_light.call_args.kwargs
        self.assertEqual(sent["rgb"], 0x112233)      # the keyboard's colour
        self.assertEqual(sent["brightness"], 2)      # the change that was asked for
        self.assertTrue(result["ok"])

    def test_changing_the_colour_sends_the_form_value(self):
        keyboard = self._keyboard(0x112233)
        body = {"mode": "LightBreath", "brightness": 2, "speed": 1,
                "rgb": 0xFF0000, "dazzle": False, "option": 0}
        with patch("butler.server.DEV", self._manager(keyboard)):
            Handler.__new__(Handler)._set_light(body)

        self.assertEqual(keyboard.set_light.call_args.kwargs["rgb"], 0xFF0000)

    def test_picking_a_side_effect_keeps_the_keyboard_colour(self):
        keyboard = self._keyboard(0x445566)
        body = {"mode": "LightSnake", "brightness": 2, "speed": 1,
                "rgb": 0xFF0000, "dazzle": False, "option": 0, "keepColor": True}
        with patch("butler.server.DEV", self._manager(keyboard)):
            result = Handler.__new__(Handler)._set_side_light(body)

        self.assertEqual(keyboard.set_side_light.call_args.kwargs["rgb"], 0x445566)
        self.assertTrue(result["ok"])

    def test_keep_color_falls_back_to_the_form_when_the_read_fails(self):
        keyboard = self._keyboard(0x112233)
        keyboard.get_light.return_value = None
        body = {"mode": "LightBreath", "brightness": 2, "speed": 1,
                "rgb": 0xFF0000, "dazzle": False, "option": 0, "keepColor": True}
        with patch("butler.server.DEV", self._manager(keyboard)):
            Handler.__new__(Handler)._set_light(body)

        self.assertEqual(keyboard.set_light.call_args.kwargs["rgb"], 0xFF0000)

    def test_keep_color_uses_the_remembered_colour_over_a_stale_form(self):
        keyboard = self._keyboard(0x00FFFF)
        keyboard.get_light.return_value = None
        manager = self._manager(keyboard)
        manager.last_colors["light"] = 0xFFCF18
        body = {"mode": "LightBreath", "brightness": 2, "speed": 1,
                "rgb": 0x00FFFF, "dazzle": False, "option": 0, "keepColor": True}
        with patch("butler.server.DEV", manager):
            Handler.__new__(Handler)._set_light(body)

        self.assertEqual(keyboard.set_light.call_args.kwargs["rgb"], 0xFFCF18)
        self.assertEqual(manager.last_colors["light"], 0xFFCF18)

    def test_keep_color_past_user_picture_uses_the_last_real_colour(self):
        # User picture stores the fixed cyan placeholder; switching away must
        # not repaint the keyboard cyan.
        keyboard = self._keyboard(0x00FFFF)
        keyboard.get_light.return_value = _light(0x00C8C8, "LightUserPicture")
        manager = self._manager(keyboard)
        manager.last_colors["light"] = 0x3366CC
        body = {"mode": "LightBreath", "brightness": 2, "speed": 1,
                "rgb": 0x00C8C8, "dazzle": False, "option": 0, "keepColor": True}
        with patch("butler.server.DEV", manager):
            Handler.__new__(Handler)._set_light(body)

        self.assertEqual(keyboard.set_light.call_args.kwargs["rgb"], 0x3366CC)

    def test_explicit_colour_change_updates_the_remembered_colour(self):
        keyboard = self._keyboard(0x112233)
        manager = self._manager(keyboard)
        body = {"mode": "LightBreath", "brightness": 2, "speed": 1,
                "rgb": 0x00FF00, "dazzle": False, "option": 0}
        with patch("butler.server.DEV", manager):
            Handler.__new__(Handler)._set_light(body)

        self.assertEqual(keyboard.set_light.call_args.kwargs["rgb"], 0x00FF00)
        self.assertEqual(manager.last_colors["light"], 0x00FF00)


class LightParseTests(unittest.TestCase):
    def test_music_flow_reads_the_stored_colour_not_cyan(self):
        # 0x24: option 2, low nibble 4 = dazzle off (not the cyan index 4).
        parsed = Keyboard._parse_light(bytes([0x87, 0x16, 0x02, 0x04, 0x24,
                                              0xFF, 0xCF, 0x18, 0]))
        self.assertEqual(parsed["mode"], "LightMusicFollow2")
        self.assertEqual(parsed["rgb"], 0xFFCF18)
        self.assertFalse(parsed["dazzle"])

    def test_music_flow_dazzle_on_keeps_the_stored_colour(self):
        # Low nibble 0 = dazzle on, which used to map to the red index.
        parsed = Keyboard._parse_light(bytes([0x87, 0x16, 0x02, 0x04, 0x20,
                                              0xFF, 0xCF, 0x18, 0]))
        self.assertEqual(parsed["rgb"], 0xFFCF18)
        self.assertTrue(parsed["dazzle"])

    def test_user_picture_does_not_map_low_nibble_to_red(self):
        parsed = Keyboard._parse_light(bytes([0x87, 13, 0x02, 0x04, 0x00,
                                              0x00, 0xC8, 0xC8, 0]))
        self.assertEqual(parsed["mode"], "LightUserPicture")
        self.assertEqual(parsed["rgb"], 0x00C8C8)

    def test_regular_effect_keeps_the_common_colour_index_mapping(self):
        parsed = Keyboard._parse_light(bytes([0x87, 4, 0x02, 0x04, 0x05,
                                              0, 0, 0, 0]))
        self.assertEqual(parsed["rgb"], 0x0000FF)


if __name__ == "__main__":
    unittest.main()