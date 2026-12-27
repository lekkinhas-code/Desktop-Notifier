"""Check that closing the window says "still running in the tray" only the first time.

Builds the real main window off-screen, with the settings file in a temporary
folder and the alarm file and the scheduler replaced. Tray notifications are
recorded instead of shown.
"""

import os
import tempfile
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication

import main
from tests.qt_helpers import delete_now

NOTICE_TEXT = "App minimized to hidden icons. Your alarms are still active!"


def no_saved_alarms(window):
    window.alarms = []
    window.update_table_display()


@patch.object(main.MainWindow, "save_alarms", lambda window: True)
@patch.object(main.MainWindow, "_start_scheduler", lambda window: None)
@patch.object(main.MainWindow, "load_alarms", no_saved_alarms)
class TrayNoticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.temp_dir = temp_dir.name
        self.use_settings_file(os.path.join(self.temp_dir, "settings.ini"))
        self.addCleanup(self.app.setStyleSheet, "")
        self.notices = []

    def use_settings_file(self, path):
        patcher = patch.object(main, "SETTINGS_FILE", path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.settings_file = path

    def start_app(self):
        """Starts the app, as after a fresh launch, recording its tray notifications."""
        window = main.MainWindow()
        self.addCleanup(delete_now, window)
        window.tray_icon.showMessage = lambda title, text, *args: self.notices.append(text)
        return window

    def close_and_reopen(self, window):
        window.show()
        window.close()  # The "X" button: hides the window to the tray
        self.assertFalse(window.isVisible())

    def test_first_close_shows_the_notice_and_remembers_it(self):
        window = self.start_app()

        self.close_and_reopen(window)

        self.assertEqual(self.notices, [NOTICE_TEXT])
        saved = QSettings(self.settings_file, QSettings.Format.IniFormat)
        self.assertTrue(saved.value(main.TRAY_NOTICE_SHOWN_KEY, False, type=bool))

    def test_later_closes_dont_show_it_again(self):
        window = self.start_app()

        for _ in range(3):
            self.close_and_reopen(window)

        self.assertEqual(self.notices, [NOTICE_TEXT])

    def test_next_start_doesnt_show_it_again(self):
        self.close_and_reopen(self.start_app())
        self.notices.clear()

        self.close_and_reopen(self.start_app())

        self.assertEqual(self.notices, [])

    def test_shown_once_per_run_if_settings_cant_be_saved(self):
        # A folder where the settings file should be makes every save fail
        self.use_settings_file(self.temp_dir)
        window = self.start_app()

        for _ in range(3):
            self.close_and_reopen(window)
        self.assertEqual(self.notices, [NOTICE_TEXT])

        # Nothing could be remembered, so the next start tells the user again
        self.close_and_reopen(self.start_app())
        self.assertEqual(self.notices, [NOTICE_TEXT, NOTICE_TEXT])

    def test_theme_and_notice_are_both_remembered(self):
        window = self.start_app()
        combo = window.ui.Theme_comboBox
        combo.setCurrentIndex(combo.findData("light"))

        self.close_and_reopen(window)

        saved = QSettings(self.settings_file, QSettings.Format.IniFormat)
        self.assertEqual(saved.value("theme"), "light")
        self.assertTrue(saved.value(main.TRAY_NOTICE_SHOWN_KEY, False, type=bool))

    def test_alarm_notifications_still_show_every_time(self):
        window = self.start_app()
        self.close_and_reopen(window)
        self.notices.clear()

        with patch.object(main.MainWindow, "_play_alarm_sound", lambda window: None):
            for _ in range(2):
                window.on_alarm_triggered(main.Alarm("07:30", "Wake up"), False)

        self.assertEqual(len(self.notices), 2)

    def test_without_a_tray_icon_closing_quits_without_the_notice(self):
        window = self.start_app()
        window.show()
        with (
            patch.object(window.tray_icon, "isVisible", return_value=False),
            patch.object(main.MainWindow, "completely_quit") as quit_app,
        ):
            window.close()

        quit_app.assert_called_once()
        self.assertEqual(self.notices, [])


if __name__ == "__main__":
    unittest.main()
