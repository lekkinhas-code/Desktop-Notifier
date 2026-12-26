"""Check that the stylesheet and the Edit icon always agree on the theme.

Builds the real main window off-screen, with the alarm file, the scheduler
and the Windows theme replaced.
"""

import os
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

import main
from app_paths import (
    DARK_THEME_FILE,
    EDIT_BLACK_BUTTON_ICON_FILE,
    EDIT_WHITE_BUTTON_ICON_FILE,
    LIGHT_THEME_FILE,
)


def no_saved_alarms(window):
    window.alarms = []
    window.update_table_display()


@patch.object(main.MainWindow, "save_alarms", lambda window: None)
@patch.object(main.MainWindow, "_start_scheduler", lambda window: None)
@patch.object(main.MainWindow, "load_alarms", no_saved_alarms)
class ThemeSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.windows_is_dark = True
        self.start_patch(
            patch.object(main.MainWindow, "is_dark_mode", lambda window: self.windows_is_dark)
        )

        self.stylesheets = []
        self.start_patch(
            patch.object(main, "load_stylesheet", lambda app, path: self.stylesheets.append(path))
        )

        self.edit_icons = []

        def record_icon(*args):
            if args and args[0] in (EDIT_WHITE_BUTTON_ICON_FILE, EDIT_BLACK_BUTTON_ICON_FILE):
                self.edit_icons.append(args[0])
            return QIcon(*args)

        self.start_patch(patch.object(main, "QIcon", side_effect=record_icon))

    def start_patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def start_app(self):
        self.stylesheets.clear()
        self.edit_icons.clear()
        window = main.MainWindow()
        self.addCleanup(window.deleteLater)
        return window

    def assert_theme(self, window, combo_text, stylesheet, edit_icon):
        self.assertEqual(window.ui.Theme_comboBox.currentText(), combo_text)
        self.assertEqual(self.stylesheets[-1], stylesheet)
        self.assertEqual(self.edit_icons[-1], edit_icon)

    def test_first_start_on_light_windows_uses_dark_theme_with_white_edit_icon(self):
        self.windows_is_dark = False
        window = self.start_app()
        self.assert_theme(window, "Dark Mode", DARK_THEME_FILE, EDIT_WHITE_BUTTON_ICON_FILE)
        self.assertEqual(len(self.stylesheets), 1)  # No flash of another theme first

    def test_picked_system_theme_follows_windows(self):
        self.windows_is_dark = False
        window = self.start_app()
        combo = window.ui.Theme_comboBox
        combo.setCurrentIndex(combo.findText("System Default"))
        self.assert_theme(window, "System Default", LIGHT_THEME_FILE, EDIT_BLACK_BUTTON_ICON_FILE)

    def test_picked_theme_is_applied(self):
        window = self.start_app()
        combo = window.ui.Theme_comboBox
        combo.setCurrentIndex(combo.findText("Light Mode"))
        self.assert_theme(window, "Light Mode", LIGHT_THEME_FILE, EDIT_BLACK_BUTTON_ICON_FILE)

    def test_renamed_combo_text_still_works(self):
        window = self.start_app()
        combo = window.ui.Theme_comboBox
        light_index = combo.findData("light")
        combo.setItemText(light_index, "Modo Claro")  # e.g. a translation

        combo.setCurrentIndex(light_index)  # Used to raise UnboundLocalError

        self.assertEqual(self.stylesheets[-1], LIGHT_THEME_FILE)
        self.assertEqual(self.edit_icons[-1], EDIT_BLACK_BUTTON_ICON_FILE)


if __name__ == "__main__":
    unittest.main()
