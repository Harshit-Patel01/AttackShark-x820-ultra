"""The lighting form must not repaint the keyboard when only the effect changes.

`keepColor` (sent by the Lighting tab for an effect, dazzle, brightness or speed
change) makes the server reuse the colour the keyboard already reports, so
picking a preset no longer overwrites the user's configured colour with whatever
the colour picker happens to show. An explicit colour change sends the form value.
"""
import unittest
from unittest.mock import Mock, patch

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


if __name__ == "__main__":
    unittest.main()