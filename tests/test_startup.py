"""The startup toggle must talk to the per-user Run key and nothing else.

Tests never touch the real registry: reads only happen through `startup_state`,
and writes are patched away.
"""
import unittest
from unittest.mock import MagicMock, patch

from butler import server


class StartupCommandTests(unittest.TestCase):
    def test_command_is_quoted_and_starts_hidden(self):
        command = server.startup_command()
        self.assertTrue(command.startswith('"'))
        self.assertIn('"', command[1:])          # a second quoted path or exe
        self.assertTrue(command.endswith("--no-browser"))

    def test_state_reports_the_expected_shape(self):
        state = server.startup_state()
        for key in ("enabled", "command", "current", "stale"):
            self.assertIn(key, state)
        self.assertIsInstance(state["enabled"], bool)


class StartupWriteTests(unittest.TestCase):
    def _key(self):
        key = MagicMock()
        key.__enter__.return_value = key
        key.__exit__.return_value = False
        return key

    def test_enabling_writes_the_run_value(self):
        key = self._key()
        with patch("winreg.CreateKeyEx", return_value=key) as create, \
                patch("winreg.SetValueEx") as set_value, \
                patch.object(server, "startup_state", return_value={"enabled": True}):
            result = server.set_startup(True)

        create.assert_called_once()
        set_value.assert_called_once()
        args = set_value.call_args.args            # key, name, reserved, type, data
        self.assertEqual(args[1], server.STARTUP_NAME)
        self.assertIn("--no-browser", args[4])
        self.assertTrue(result["enabled"])

    def test_disabling_deletes_the_run_value(self):
        key = self._key()
        with patch("winreg.OpenKey", return_value=key), \
                patch("winreg.DeleteValue") as delete_value, \
                patch.object(server, "startup_state", return_value={"enabled": False}):
            result = server.set_startup(False)

        delete_value.assert_called_once()
        self.assertEqual(delete_value.call_args.args[1], server.STARTUP_NAME)
        self.assertFalse(result["enabled"])

    def test_a_missing_value_is_not_an_error(self):
        with patch("winreg.OpenKey", side_effect=FileNotFoundError), \
                patch.object(server, "startup_state", return_value={"enabled": False}):
            result = server.set_startup(False)
        self.assertFalse(result["enabled"])


if __name__ == "__main__":
    unittest.main()