import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from timesheet.settings import SettingsStore


class SettingsStoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "settings.json"
        self.store = SettingsStore(self.path)
        self.store.update(theme="dark", automatic_backup_enabled=False)

    def test_update_preserves_unrelated_settings(self):
        self.store.update(theme="light")
        self.assertEqual(self.store.load(), {
            "theme": "light", "automatic_backup_enabled": False,
        })

    def test_failed_replace_preserves_settings_and_cleans_up(self):
        with patch.object(Path, "replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.store.update(theme="light")
        self.assertEqual(self.store.load()["theme"], "dark")
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_update_aborts_when_existing_settings_cannot_be_read(self):
        with patch.object(Path, "read_text", side_effect=PermissionError):
            self.assertEqual(self.store.load(), {})
            with self.assertRaises(PermissionError):
                self.store.update(theme="light")
        self.assertEqual(self.store.load()["theme"], "dark")
