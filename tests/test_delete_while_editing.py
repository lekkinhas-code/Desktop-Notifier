"""Check what happens to the edit form when the alarm being edited disappears.

Builds the real main window off-screen. The alarm and settings files, the
scheduler and the dialogs are replaced, so nothing on disk changes and nothing
pops up. Deleting is always confirmed (test_delete_confirmation.py covers the
question itself).
"""

import os
import tempfile
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QTime
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import main
from tests.qt_helpers import delete_now
from alarm_model import Alarm


class DeleteWhileEditingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.wake_up = Alarm("07:30", "Wake up")
        self.gym = Alarm("18:00", "Gym")
        self.saves = 0
        self.warnings = []

        def count_save(window):
            self.saves += 1

        def load_two_alarms(window):
            window.alarms = [self.wake_up, self.gym]
            window.update_table_display()

        def record_warning(parent, title, text):
            self.warnings.append(title)

        for patcher in (
            patch.object(main, "SETTINGS_FILE", os.path.join(temp_dir.name, "settings.ini")),
            patch.object(main.MainWindow, "save_alarms", count_save),
            patch.object(main.MainWindow, "_start_scheduler", lambda window: None),
            # A new alarm for the current minute goes off at once; keep it quiet
            patch.object(main.MainWindow, "_play_alarm_sound", lambda window: None),
            patch.object(main.MainWindow, "load_alarms", load_two_alarms),
            patch.object(main.QMessageBox, "warning", side_effect=record_warning),
            patch.object(main.MainWindow, "_confirm_delete", lambda window, alarm: True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.window = main.MainWindow()
        self.addCleanup(delete_now, self.window)
        self.addCleanup(self.app.setStyleSheet, "")
        self.window.show()
        QTest.qWaitForWindowExposed(self.window)
        self.ui = self.window.ui

    def start_editing(self, row):
        self.ui.Alert_tableView.selectRow(row)
        self.window.handle_edit_alarm()
        self.assertIsNotNone(self.window.editing_alarm_id)

    def change_form(self, name, hours, minutes):
        self.ui.Name_lineEdit.setText(name)
        self.ui.Alert_timeEdit.setTime(QTime(hours, minutes))

    def assert_new_alarm_mode(self):
        self.assertIsNone(self.window.editing_alarm_id)
        self.assertEqual(self.ui.Title_label.text(), "New Alarm")
        self.assertEqual(self.ui.Create_pushButton.text(), "Create New Alarm")
        self.assertEqual(self.window.Edit_pushButton.text(), "Edit Alarm")

    def test_deleting_the_alarm_being_edited_leaves_edit_mode(self):
        # The issue's steps: edit an alarm, then delete it while it's still selected
        self.start_editing(0)
        self.window.delete_alarm()

        self.assertEqual(self.window.alarms, [self.gym])
        self.assert_new_alarm_mode()
        self.assertEqual(self.ui.Name_lineEdit.text(), "")

        # The button now creates a new alarm instead of updating a missing one
        self.change_form("Read", 21, 0)
        self.window.handle_save_clicked()
        self.assertEqual([alarm.title for alarm in self.window.alarms], ["Gym", "Read"])
        self.assertEqual(self.warnings, [])

    def test_deleting_another_alarm_keeps_editing(self):
        self.start_editing(0)  # Wake up
        self.change_form("Wake up early", 6, 45)

        self.ui.Alert_tableView.selectRow(1)  # Gym
        self.window.delete_alarm()

        self.assertEqual(self.window.editing_alarm_id, self.wake_up.id)
        self.assertEqual(self.ui.Name_lineEdit.text(), "Wake up early")
        self.assertEqual(self.ui.Create_pushButton.text(), "Update Alarm")

        self.window.handle_save_clicked()
        self.assertEqual(self.window.alarms, [self.wake_up])
        self.assertEqual(self.wake_up.title, "Wake up early")
        self.assertEqual(self.wake_up.time_str, "06:45")

    def test_update_of_a_missing_alarm_warns_and_keeps_the_changes(self):
        self.start_editing(0)
        self.change_form("Wake up early", 6, 45)
        self.window.alarms.remove(self.wake_up)  # Gone some other way
        saves_before = self.saves

        self.window.handle_save_clicked()

        self.assertEqual(self.warnings, ["Alarm not found"])
        self.assertEqual(self.saves, saves_before)
        self.assertEqual(self.wake_up.title, "Wake up")  # Not secretly updated
        self.assert_new_alarm_mode()
        self.assertEqual(self.ui.Name_lineEdit.text(), "Wake up early")
        self.assertEqual(self.ui.Alert_timeEdit.time().toString("HH:mm"), "06:45")

        # Clicking again saves the changes as a new alarm
        self.window.handle_save_clicked()
        self.assertEqual(
            [(alarm.time_str, alarm.title) for alarm in self.window.alarms],
            [("18:00", "Gym"), ("06:45", "Wake up early")],
        )


if __name__ == "__main__":
    unittest.main()
