"""Check that the stylesheet, the Edit icon and the saved theme always agree.

Builds the real main window off-screen, with the settings file in a temporary
folder and the alarm file, the scheduler and the Windows theme replaced.
"""

import os
import tempfile
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QSettings
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

import main
from tests.qt_helpers import delete_now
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
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        # The folder doesn't exist yet, like on a first run
        self.settings_file = os.path.join(temp_dir.name, "Alarms", "settings.ini")
        self.start_patch(patch.object(main, "SETTINGS_FILE", self.settings_file))

        # Windows' two settings: "Windows mode" (taskbar) and "app mode" (windows)
        self.taskbar_is_dark = True
        self.apps_are_dark = True
        self.start_patch(
            patch.object(main.MainWindow, "is_dark_mode", lambda window: self.taskbar_is_dark)
        )
        self.start_patch(
            patch.object(main.MainWindow, "apps_use_dark_mode", lambda window: self.apps_are_dark)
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

    def save_setting(self, theme):
        settings = QSettings(self.settings_file, QSettings.Format.IniFormat)
        settings.setValue("theme", theme)
        settings.sync()

    def saved_setting(self):
        return QSettings(self.settings_file, QSettings.Format.IniFormat).value("theme")

    def start_app(self):
        self.stylesheets.clear()
        self.edit_icons.clear()
        window = main.MainWindow()
        self.addCleanup(delete_now, window)
        return window

    def assert_theme(self, window, combo_text, stylesheet, edit_icon):
        self.assertEqual(window.ui.Theme_comboBox.currentText(), combo_text)
        self.assertEqual(self.stylesheets[-1], stylesheet)
        self.assertEqual(self.edit_icons[-1], edit_icon)

    def test_first_start_on_light_windows_uses_dark_theme_with_white_edit_icon(self):
        self.taskbar_is_dark = False
        self.apps_are_dark = False
        window = self.start_app()
        self.assert_theme(window, "Dark Mode", DARK_THEME_FILE, EDIT_WHITE_BUTTON_ICON_FILE)
        self.assertEqual(len(self.stylesheets), 1)  # No flash of another theme first

    def test_starts_with_saved_light_theme(self):
        self.save_setting("light")
        window = self.start_app()
        self.assert_theme(window, "Light Mode", LIGHT_THEME_FILE, EDIT_BLACK_BUTTON_ICON_FILE)

    def test_saved_system_theme_follows_the_app_mode_not_the_taskbar(self):
        self.save_setting("system")
        for apps_are_dark, stylesheet, edit_icon in [
            (True, DARK_THEME_FILE, EDIT_WHITE_BUTTON_ICON_FILE),
            (False, LIGHT_THEME_FILE, EDIT_BLACK_BUTTON_ICON_FILE),
        ]:
            with self.subTest(apps_are_dark=apps_are_dark):
                self.apps_are_dark = apps_are_dark
                self.taskbar_is_dark = not apps_are_dark  # Windows "Custom" mode
                window = self.start_app()
                self.assert_theme(window, "System Default", stylesheet, edit_icon)

    def test_picked_system_theme_follows_the_app_mode(self):
        # The issue's setup: dark taskbar, light apps
        self.taskbar_is_dark = True
        self.apps_are_dark = False
        window = self.start_app()
        combo = window.ui.Theme_comboBox
        combo.setCurrentIndex(combo.findText("System Default"))
        self.assert_theme(window, "System Default", LIGHT_THEME_FILE, EDIT_BLACK_BUTTON_ICON_FILE)

    def test_tray_and_window_icons_still_follow_the_taskbar(self):
        self.save_setting("system")
        for taskbar_is_dark, icon in [(True, main.WHITE_ICON_FILE), (False, main.BLACK_ICON_FILE)]:
            with self.subTest(taskbar_is_dark=taskbar_is_dark):
                self.taskbar_is_dark = taskbar_is_dark
                self.apps_are_dark = not taskbar_is_dark
                window = self.start_app()
                self.assertEqual(window._current_icon_path(), icon)

    def test_picked_theme_is_applied_saved_and_used_next_start(self):
        window = self.start_app()
        combo = window.ui.Theme_comboBox
        combo.setCurrentIndex(combo.findText("Light Mode"))

        self.assert_theme(window, "Light Mode", LIGHT_THEME_FILE, EDIT_BLACK_BUTTON_ICON_FILE)
        self.assertEqual(self.saved_setting(), "light")

        next_start = self.start_app()
        self.assert_theme(next_start, "Light Mode", LIGHT_THEME_FILE, EDIT_BLACK_BUTTON_ICON_FILE)

    def test_unknown_saved_theme_falls_back_to_dark(self):
        self.save_setting("Light Mode")  # Display text, not a key
        window = self.start_app()
        self.assert_theme(window, "Dark Mode", DARK_THEME_FILE, EDIT_WHITE_BUTTON_ICON_FILE)

    def test_renamed_combo_text_still_works(self):
        window = self.start_app()
        combo = window.ui.Theme_comboBox
        light_index = combo.findData("light")
        combo.setItemText(light_index, "Modo Claro")  # e.g. a translation

        combo.setCurrentIndex(light_index)  # Used to raise UnboundLocalError

        self.assertEqual(self.stylesheets[-1], LIGHT_THEME_FILE)
        self.assertEqual(self.edit_icons[-1], EDIT_BLACK_BUTTON_ICON_FILE)
        self.assertEqual(self.saved_setting(), "light")


if __name__ == "__main__":
    unittest.main()
