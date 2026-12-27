"""Check that the app follows Windows switching between light and dark while it runs.

Builds the real main window off-screen with the two Windows settings faked.
Qt's off-screen mode has no real Windows windows, so the WM_SETTINGCHANGE
message Windows broadcasts is built in memory and handed to nativeEvent() the
way Qt does it.
"""

import ctypes
import os
import tempfile
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import sip
from PyQt6.QtCore import QByteArray
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

import main
from tests.qt_helpers import delete_now
from app_paths import (
    EDIT_BLACK_BUTTON_ICON_FILE,
    EDIT_WHITE_BUTTON_ICON_FILE,
    LIGHT_THEME_FILE,
)

WM_PAINT = 0x000F


class WindowsThemeChangeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.settings_file = os.path.join(temp_dir.name, "settings.ini")
        self.taskbar_is_dark = True
        self.apps_are_dark = True
        self.stylesheets = []
        self.icon_paths = []  # Every icon file the app loads, in order

        def record_icon(*args):
            if args and isinstance(args[0], str):
                self.icon_paths.append(args[0])
            return QIcon(*args)

        for patcher in (
            patch.object(main, "SETTINGS_FILE", self.settings_file),
            patch.object(main.MainWindow, "_start_scheduler", lambda window: None),
            patch.object(main.MainWindow, "load_alarms", lambda window: None),
            patch.object(main.MainWindow, "is_dark_mode", lambda window: self.taskbar_is_dark),
            patch.object(
                main.MainWindow, "apps_use_dark_mode", lambda window: self.apps_are_dark
            ),
            patch.object(main, "load_stylesheet", lambda app, path: self.stylesheets.append(path)),
            patch.object(main, "QIcon", side_effect=record_icon),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def start_app(self, theme):
        settings = main.QSettings(self.settings_file, main.QSettings.Format.IniFormat)
        settings.setValue("theme", theme)
        settings.sync()

        window = main.MainWindow()
        self.addCleanup(delete_now, window)

        # Note which icon file each setIcon call used
        self.tray_icons = []
        self.window_icons = []
        real_tray_set_icon = window.tray_icon.setIcon
        real_window_set_icon = window.setWindowIcon

        def tray_set_icon(icon):
            self.tray_icons.append(self.icon_paths[-1] if self.icon_paths else None)
            real_tray_set_icon(icon)

        def window_set_icon(icon):
            self.window_icons.append(self.icon_paths[-1])
            real_window_set_icon(icon)

        window.tray_icon.setIcon = tray_set_icon
        window.setWindowIcon = window_set_icon
        self.stylesheets.clear()
        self.icon_paths.clear()
        return window

    def send_setting_change(self, window, text, message=main.WM_SETTINGCHANGE):
        """Hands window a Windows message as Qt does, with text as its lParam string."""
        buffer = ctypes.create_unicode_buffer(text) if text is not None else None
        msg = main.wintypes.MSG()
        msg.message = message
        msg.lParam = ctypes.addressof(buffer) if buffer is not None else 0
        return window.nativeEvent(
            QByteArray(b"windows_generic_MSG"), sip.voidptr(ctypes.addressof(msg))
        )

    # --- Following a change ---

    def test_taskbar_switch_updates_the_tray_and_window_icons(self):
        window = self.start_app("dark")
        self.taskbar_is_dark = False  # Windows mode switched to Light

        window.follow_windows_theme()

        self.assertEqual(self.tray_icons, [main.BLACK_ICON_FILE])
        self.assertEqual(self.window_icons, [main.BLACK_ICON_FILE])

    def test_system_default_theme_follows_the_app_mode_switch(self):
        window = self.start_app("system")
        self.apps_are_dark = False  # App mode switched to Light

        window.follow_windows_theme()

        self.assertEqual(self.stylesheets, [LIGHT_THEME_FILE])
        self.assertIn(EDIT_BLACK_BUTTON_ICON_FILE, self.icon_paths)
        self.assertNotIn(EDIT_WHITE_BUTTON_ICON_FILE, self.icon_paths)

    def test_fixed_themes_keep_their_stylesheet(self):
        for theme in ("dark", "light"):
            with self.subTest(theme=theme):
                window = self.start_app(theme)
                self.apps_are_dark = not self.apps_are_dark

                window.follow_windows_theme()

                self.assertEqual(self.stylesheets, [])
                self.assertEqual(len(self.tray_icons), 1)  # Icons still follow the taskbar

    def test_reopening_from_the_tray_catches_up(self):
        window = self.start_app("system")
        self.taskbar_is_dark = False
        self.apps_are_dark = False

        window.show_window()

        self.assertEqual(self.tray_icons, [main.BLACK_ICON_FILE])
        self.assertEqual(self.stylesheets, [LIGHT_THEME_FILE])

    # --- Noticing the change ---

    @unittest.skipUnless(main.IS_WINDOWS, "WM_SETTINGCHANGE is a Windows message")
    def test_immersive_color_set_message_updates_the_app(self):
        window = self.start_app("system")
        self.taskbar_is_dark = False
        self.apps_are_dark = False

        result = self.send_setting_change(window, "ImmersiveColorSet")

        self.assertEqual(self.tray_icons, [main.BLACK_ICON_FILE])
        self.assertEqual(self.stylesheets, [LIGHT_THEME_FILE])
        self.assertFalse(result[0])  # Still passed on to Qt

    @unittest.skipUnless(main.IS_WINDOWS, "WM_SETTINGCHANGE is a Windows message")
    def test_other_messages_are_ignored(self):
        window = self.start_app("system")
        with patch.object(window, "follow_windows_theme") as follow:
            self.send_setting_change(window, "intl")  # e.g. region settings changed
            self.send_setting_change(window, None)  # A setting change without text
            self.send_setting_change(window, "ImmersiveColorSet", message=WM_PAINT)
        follow.assert_not_called()

    @unittest.skipUnless(main.IS_WINDOWS, "WM_SETTINGCHANGE is a Windows message")
    def test_result_is_always_one_qt_can_use(self):
        # Qt crashed when nativeEvent's result was None. Windows sends a window
        # many messages as it opens, so every one must give back a number.
        window = self.start_app("system")
        for text, message in (
            ("ImmersiveColorSet", main.WM_SETTINGCHANGE),
            ("intl", main.WM_SETTINGCHANGE),
            (None, main.WM_SETTINGCHANGE),
            (None, WM_PAINT),
        ):
            with self.subTest(text=text, message=message):
                handled, result = self.send_setting_change(window, text, message)
                self.assertIs(handled, False)
                self.assertIsInstance(result, int)


if __name__ == "__main__":
    unittest.main()
