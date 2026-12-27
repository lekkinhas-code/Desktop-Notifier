"""Check that a failed save is never silent and is retried until it works.

Builds the real main window off-screen. The settings file and the scheduler are
replaced, tray notifications and message boxes are recorded instead of shown,
and the app is never actually quit.
"""

import os
import pickle
import tempfile
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QTime
from PyQt6.QtWidgets import QApplication

import alarm_storage
import main
from tests.qt_helpers import delete_now


class SaveErrorTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.temp_dir = temp_dir.name
        self.message_boxes = []

        def record_message_box(parent, title, text):
            self.message_boxes.append(title)

        for patcher in (
            patch.object(main, "SETTINGS_FILE", os.path.join(self.temp_dir, "settings.ini")),
            patch.object(main.MainWindow, "_start_scheduler", lambda window: None),
            # A new alarm for the current minute goes off at once; keep it quiet
            patch.object(main.MainWindow, "_play_alarm_sound", lambda window: None),
            patch.object(main.MainWindow, "load_alarms", lambda window: None),
            patch.object(main.QMessageBox, "warning", side_effect=record_message_box),
            patch.object(main.QApplication, "quit"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.app.setStyleSheet, "")

        self.window = main.MainWindow()
        self.addCleanup(delete_now, self.window)
        self.window.scheduler = main.AlarmScheduler(lambda: [], parent=self.window)

        self.notifications = []
        self.window.tray_icon.showMessage = lambda title, *rest: self.notifications.append(title)

    def add_alarm(self, name):
        self.window.ui.Name_lineEdit.setText(name)
        self.window.ui.Alert_timeEdit.setTime(QTime(21, 0))
        self.window.handle_save_clicked()

    def retry_now(self):
        """What the retry timer does when it fires."""
        self.window._save_retry_timer.timeout.emit()


class FailedSaveTests(SaveErrorTestCase):
    def setUp(self):
        super().setUp()
        self.save_error = PermissionError("in use")
        self.saved = []

        def fake_save(alarms):
            if self.save_error is not None:
                raise self.save_error
            self.saved.append([alarm.title for alarm in alarms])

        patcher = patch.object(main, "save_alarms", side_effect=fake_save)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_failed_save_tells_the_user_and_schedules_a_retry(self):
        self.add_alarm("Read")

        self.assertEqual(self.notifications, ["Couldn't save your alarms"])
        self.assertTrue(self.window._save_retry_timer.isActive())
        self.assertEqual([alarm.title for alarm in self.window.alarms], ["Read"])

    def test_more_failures_dont_repeat_the_notification(self):
        self.add_alarm("Read")
        self.add_alarm("Gym")
        self.retry_now()

        self.assertEqual(self.notifications, ["Couldn't save your alarms"])
        self.assertTrue(self.window._save_retry_timer.isActive())

    def test_retry_saves_every_change_and_says_so(self):
        self.add_alarm("Read")
        self.add_alarm("Gym")

        self.save_error = None
        self.retry_now()

        self.assertEqual(self.saved, [["Read", "Gym"]])
        self.assertFalse(self.window._save_retry_timer.isActive())
        self.assertEqual(self.notifications, ["Couldn't save your alarms", "Alarms saved"])

    def test_a_new_problem_after_recovering_is_reported_again(self):
        self.add_alarm("Read")
        self.save_error = None
        self.retry_now()

        self.save_error = OSError("disk full")
        self.add_alarm("Gym")

        self.assertEqual(
            self.notifications,
            ["Couldn't save your alarms", "Alarms saved", "Couldn't save your alarms"],
        )

    def test_quitting_tries_once_more_and_warns_if_it_still_fails(self):
        self.add_alarm("Read")

        self.window.completely_quit()

        self.assertEqual(self.message_boxes, ["Alarms not saved"])
        self.assertFalse(self.window._save_retry_timer.isActive())

    def test_quitting_saves_pending_changes_without_a_warning(self):
        self.add_alarm("Read")
        self.save_error = None

        self.window.completely_quit()

        self.assertEqual(self.saved, [["Read"]])
        self.assertEqual(self.message_boxes, [])

    def test_successful_saves_stay_quiet(self):
        self.save_error = None
        self.add_alarm("Read")
        self.window.completely_quit()

        self.assertEqual(self.notifications, [])
        self.assertEqual(self.message_boxes, [])

    def test_blocked_saving_doesnt_retry_or_notify(self):
        # Saving is off when an unreadable alarm file couldn't be set aside (#33)
        self.window._saving_blocked = True
        self.add_alarm("Read")

        self.assertEqual(self.notifications, [])
        self.assertFalse(self.window._save_retry_timer.isActive())


@unittest.skipUnless(os.name == "nt", "Windows refuses to replace a file that's open")
class RealLockTests(SaveErrorTestCase):
    def test_file_held_open_by_another_program(self):
        alarms_file = os.path.join(self.temp_dir, "alarms.pkl")
        for patcher in (
            patch.object(alarm_storage, "ALARMS_FILE", alarms_file),
            patch.object(alarm_storage, "REPLACE_RETRY_DELAY", 0),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.add_alarm("Read")  # Saved normally
        reader = open(alarms_file, "rb")  # Another program opens the file
        self.addCleanup(reader.close)

        self.add_alarm("Gym")
        self.assertEqual(self.notifications, ["Couldn't save your alarms"])

        reader.close()
        self.retry_now()

        with open(alarms_file, "rb") as file:
            self.assertEqual([alarm.title for alarm in pickle.load(file)], ["Read", "Gym"])
        self.assertEqual(self.notifications, ["Couldn't save your alarms", "Alarms saved"])


if __name__ == "__main__":
    unittest.main()
