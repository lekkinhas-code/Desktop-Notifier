"""Check that quitting the app runs only once (#60).

Builds the real main window off-screen and quits it through the app's real
event loop, since QApplication.quit() only closes the windows while it runs.
The settings file and the scheduler are replaced, saving can be made to fail,
and message boxes and tray notifications are recorded instead of shown.
"""

import io
import os
import tempfile
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QTime, QTimer
from PyQt6.QtWidgets import QApplication

import main
from tests.qt_helpers import delete_now

QUIT_MESSAGE = "Closing application and stopping alarms..."


class QuitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.message_boxes = []
        self.save_attempts = 0
        self.save_fails = False
        # Lets a test act while the "Alarms not saved" warning is open
        self.while_warning_is_open = None

        def record_message_box(parent, title, text):
            self.message_boxes.append(title)
            action, self.while_warning_is_open = self.while_warning_is_open, None
            if action is not None:
                action()

        def fake_save(alarms):
            self.save_attempts += 1
            if self.save_fails:
                raise PermissionError("in use")

        for patcher in (
            patch.object(main, "SETTINGS_FILE", os.path.join(temp_dir.name, "settings.ini")),
            patch.object(main.MainWindow, "_start_scheduler", lambda window: None),
            patch.object(main.MainWindow, "load_alarms", lambda window: None),
            patch.object(main.MainWindow, "_play_alarm_sound", lambda window: None),
            patch.object(main.QMessageBox, "warning", side_effect=record_message_box),
            patch.object(main, "save_alarms", side_effect=fake_save),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.app.setStyleSheet, "")

        self.window = main.MainWindow()
        self.addCleanup(delete_now, self.window)
        self.window.tray_icon.showMessage = lambda *args: None
        self.window.show()

    def make_saves_fail(self):
        """Changes an alarm while saving fails, as when another program holds the file."""
        self.save_fails = True
        self.window.ui.Name_lineEdit.setText("Read")
        self.window.ui.Alert_timeEdit.setTime(QTime(21, 0))
        self.window.handle_save_clicked()
        self.save_attempts = 0

    def run_app_until_it_quits(self, start):
        """
        Runs the app's event loop, calls start in it, and returns what the app
        printed once it has quit.
        """
        errors = []

        def start_and_keep_errors():
            # An error raised inside the event loop would close the test run
            try:
                start()
            except Exception as error:
                errors.append(error)
                self.app.exit(2)

        safety_timer = QTimer()
        safety_timer.setSingleShot(True)
        safety_timer.timeout.connect(lambda: self.app.exit(1))
        safety_timer.start(5000)
        QTimer.singleShot(0, start_and_keep_errors)

        output = io.StringIO()
        with patch("sys.stdout", output):
            exit_code = self.app.exec()
        safety_timer.stop()

        if errors:
            raise errors[0]
        self.assertEqual(exit_code, 0, "The app didn't quit")
        return output.getvalue()

    def test_exit_completely_with_the_window_open_warns_once(self):
        # The issue's steps: saving fails, then "Exit Completely" from the tray
        self.make_saves_fail()

        self.run_app_until_it_quits(self.window.completely_quit)

        self.assertEqual(self.message_boxes, ["Alarms not saved"])
        self.assertEqual(self.save_attempts, 1)

    def test_exit_completely_with_the_window_open_quits_once(self):
        output = self.run_app_until_it_quits(self.window.completely_quit)

        self.assertEqual(output.count(QUIT_MESSAGE), 1)
        self.assertEqual(self.message_boxes, [])

    def test_exit_completely_closes_the_window(self):
        self.run_app_until_it_quits(self.window.completely_quit)

        self.assertFalse(self.window.isVisible())
        self.assertFalse(self.window.tray_icon.isVisible())

    def test_exit_completely_with_the_window_in_the_tray_quits_once(self):
        self.make_saves_fail()
        self.window.hide()

        output = self.run_app_until_it_quits(self.window.completely_quit)

        self.assertEqual(output.count(QUIT_MESSAGE), 1)
        self.assertEqual(self.message_boxes, ["Alarms not saved"])

    def test_closing_the_window_without_a_tray_icon_quits_once(self):
        # e.g. when Explorer isn't running, closing the window quits the app
        self.make_saves_fail()
        self.window.tray_icon.hide()

        output = self.run_app_until_it_quits(self.window.close)

        self.assertEqual(output.count(QUIT_MESSAGE), 1)
        self.assertEqual(self.message_boxes, ["Alarms not saved"])
        self.assertFalse(self.window.isVisible())

    def test_exit_completely_again_while_the_warning_is_open_does_nothing(self):
        self.make_saves_fail()
        # The tray menu still works while the warning is open
        self.while_warning_is_open = self.window.completely_quit

        output = self.run_app_until_it_quits(self.window.completely_quit)

        self.assertEqual(output.count(QUIT_MESSAGE), 1)
        self.assertEqual(self.message_boxes, ["Alarms not saved"])
        self.assertEqual(self.save_attempts, 1)

    def test_closing_the_window_with_a_tray_icon_still_hides_it(self):
        with patch("sys.stdout", io.StringIO()):
            self.window.close()

        self.assertFalse(self.window.isVisible())
        self.assertTrue(self.window.tray_icon.isVisible())

        # And "Exit Completely" still quits afterwards
        output = self.run_app_until_it_quits(self.window.completely_quit)
        self.assertEqual(output.count(QUIT_MESSAGE), 1)


if __name__ == "__main__":
    unittest.main()
