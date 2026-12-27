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
        self.assertFalse(main.MainWindow.apps_use_dark_mode(None))

    def test_registry_read_error_uses_light_fallback(self, registry):
        registry.QueryValueEx.side_effect = OSError("read failed")
        self.assertFalse(main.MainWindow.is_dark_mode(None))
        self.assertFalse(main.MainWindow.apps_use_dark_mode(None))

    def test_system_theme_is_respected(self, registry):
        for value, expected in [(0, True), (1, False)]:
            with self.subTest(value=value):
                registry.QueryValueEx.return_value = (value, 4)
                self.assertIs(main.MainWindow.is_dark_mode(None), expected)
                self.assertIs(main.MainWindow.apps_use_dark_mode(None), expected)

    def test_taskbar_and_app_mode_read_their_own_settings(self, registry):
        # Windows "Custom" mode: dark taskbar, light apps
        values = {"SystemUsesLightTheme": 0, "AppsUseLightTheme": 1}
        registry.QueryValueEx.side_effect = lambda key, name: (values[name], 4)

        self.assertTrue(main.MainWindow.is_dark_mode(None))
        self.assertFalse(main.MainWindow.apps_use_dark_mode(None))


class OtherPlatformTests(unittest.TestCase):
    def test_other_platforms_count_as_dark(self):
        with patch.object(main, "IS_WINDOWS", False):
            self.assertTrue(main.MainWindow.is_dark_mode(None))
            self.assertTrue(main.MainWindow.apps_use_dark_mode(None))


if __name__ == "__main__":
    unittest.main()
