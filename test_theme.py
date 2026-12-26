"""Check theme detection without opening a window or reading the real registry."""

import unittest
from unittest.mock import patch

import main


@patch.object(main, "IS_WINDOWS", True)
@patch.object(main, "winreg", create=True)
class ThemeTests(unittest.TestCase):
    def test_unavailable_registry_uses_light_fallback(self, registry):
        registry.OpenKey.side_effect = PermissionError("access denied")
        self.assertFalse(main.MainWindow.is_dark_mode(None))

    def test_registry_read_error_uses_light_fallback(self, registry):
        registry.QueryValueEx.side_effect = OSError("read failed")
        self.assertFalse(main.MainWindow.is_dark_mode(None))

    def test_system_theme_is_respected(self, registry):
        for value, expected in [(0, True), (1, False)]:
            with self.subTest(value=value):
                registry.QueryValueEx.return_value = (value, 4)
                self.assertIs(main.MainWindow.is_dark_mode(None), expected)
