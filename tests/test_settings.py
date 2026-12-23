import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tailtray.settings import autostart_enabled, load_settings, save_settings, set_autostart


class SettingsTests(unittest.TestCase):
    def test_exit_shortcuts_are_strings_scoped_to_profile_ids(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_CONFIG_HOME": directory}):
            save_settings({"last_exit_nodes": {"p": "node", "q": "auto:any", "bad": [], "": "other"}})
            self.assertEqual(load_settings()["last_exit_nodes"], {"p": "node", "q": "auto:any"})
            save_settings({"last_exit_nodes": "invalid"})
            self.assertNotIn("last_exit_nodes", load_settings())

    def test_auth_key_profile_binding_round_trips_without_the_secret(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_CONFIG_HOME": directory}):
            save_settings({"automatic_login": True, "auth_key_profile": "p1"})
            self.assertEqual(load_settings()["auth_key_profile"], "p1")
            save_settings({"auth_key_profile": False})
            self.assertNotIn("auth_key_profile", load_settings())

    def test_settings_round_trip_and_mode(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_CONFIG_HOME": directory}):
            defaults = load_settings()
            self.assertTrue(defaults["automatic_login"])
            self.assertTrue(defaults["automatic_reconnect"])
            self.assertTrue(defaults["want_connected"])
            save_settings({"automatic_login": False})
            loaded = load_settings()
            self.assertFalse(loaded["automatic_login"])
            self.assertTrue(loaded["automatic_reconnect"])
            self.assertTrue(loaded["want_connected"])
            path = Path(directory) / "tailtray" / "config.json"
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_user_autostart_can_be_enabled_and_disabled(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_CONFIG_HOME": directory}):
            set_autostart(True)
            self.assertTrue(autostart_enabled())
            set_autostart(False)
            self.assertFalse(autostart_enabled())


if __name__ == "__main__":
    unittest.main()
