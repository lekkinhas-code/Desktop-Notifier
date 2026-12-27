"""Check what the app does when it starts with an alarm file it can't read.

Builds the real main window off-screen with the real load and save code, but
pointed at a temporary alarm file. The scheduler is off and the warning dialog
is recorded instead of shown.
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


class UnreadableAlarmsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.folder = os.path.join(temp_dir.name, "Alarms")
        os.makedirs(self.folder)
        self.alarms_file = os.path.join(self.folder, "alarms.pkl")
        self.warnings = []

        def record_warning(parent, title, text):
            self.warnings.append(text)

        for patcher in (
            patch.object(alarm_storage, "ALARMS_FILE", self.alarms_file),
            patch.object(main, "ALARMS_FILE", self.alarms_file),
            patch.object(main, "SETTINGS_FILE", os.path.join(temp_dir.name, "settings.ini")),
            patch.object(main.MainWindow, "_start_scheduler", lambda window: None),
            # A new alarm for the current minute goes off at once; keep it quiet
            patch.object(main.MainWindow, "_play_alarm_sound", lambda window: None),
            patch.object(main.QMessageBox, "warning", side_effect=record_warning),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.app.setStyleSheet, "")

        with open(self.alarms_file, "wb") as file:
            file.write(b"damaged")

    def start_app(self):
        window = main.MainWindow()
        self.addCleanup(delete_now, window)
        return window

    def add_alarm(self, window, name):
        window.ui.Name_lineEdit.setText(name)
        window.ui.Alert_timeEdit.setTime(QTime(21, 0))
        window.handle_save_clicked()

    def backups(self):
        return [name for name in os.listdir(self.folder) if ".unreadable-" in name]

    def test_starts_empty_and_says_where_the_old_file_is(self):
        window = self.start_app()

        self.assertEqual(window.alarms, [])
        self.assertEqual(window.table_model.rowCount(), 0)
        self.assertEqual(len(self.warnings), 1)
        backups = self.backups()
        self.assertEqual(len(backups), 1)
        self.assertIn(backups[0], self.warnings[0])

    def test_new_alarms_are_saved_without_touching_the_old_file(self):
        window = self.start_app()
        self.add_alarm(window, "Read")

        with open(self.alarms_file, "rb") as file:
            self.assertEqual([alarm.title for alarm in pickle.load(file)], ["Read"])
        with open(os.path.join(self.folder, self.backups()[0]), "rb") as file:
            self.assertEqual(file.read(), b"damaged")

    def test_nothing_is_saved_when_the_file_cant_be_set_aside(self):
        with patch.object(alarm_storage.os, "rename", side_effect=PermissionError("in use")):
            window = self.start_app()

        self.assertEqual(len(self.warnings), 1)
        self.assertIn("nothing will be saved", self.warnings[0])

        self.add_alarm(window, "Read")  # Shown in the window, but not saved

        self.assertEqual([alarm.title for alarm in window.alarms], ["Read"])
        with open(self.alarms_file, "rb") as file:
            self.assertEqual(file.read(), b"damaged")

    def test_readable_file_shows_no_warning(self):
        alarm_storage.save_alarms([main.Alarm("07:30", "Wake up")])

        window = self.start_app()

        self.assertEqual([alarm.title for alarm in window.alarms], ["Wake up"])
        self.assertEqual(self.warnings, [])
        self.assertEqual(self.backups(), [])


if __name__ == "__main__":
    unittest.main()
