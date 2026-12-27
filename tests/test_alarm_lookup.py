"""Check that table actions find their alarm by id, even when the row order differs from the list.

Builds the real main window off-screen. The alarm and settings files and the
scheduler are replaced, so nothing on disk changes. Deleting is always
confirmed, so no dialog opens (test_delete_confirmation.py covers it).
"""

import os
import tempfile
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import main
from tests.qt_helpers import delete_now
from alarm_model import Alarm


class AlarmLookupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.gym = Alarm("18:00", "Gym")
        self.wake_up = Alarm("07:30", "Wake up")
        self.saves = 0

        def count_save(window):
            self.saves += 1

        def load_two_alarms(window):
            window.alarms = [self.gym, self.wake_up]
            window.update_table_display()

        for patcher in (
            patch.object(main, "SETTINGS_FILE", os.path.join(temp_dir.name, "settings.ini")),
            patch.object(main.MainWindow, "save_alarms", count_save),
            patch.object(main.MainWindow, "_start_scheduler", lambda window: None),
            patch.object(main.MainWindow, "load_alarms", load_two_alarms),
            patch.object(main.MainWindow, "_confirm_delete", lambda window, alarm: True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.window = main.MainWindow()
        self.addCleanup(delete_now, self.window)
        self.addCleanup(self.app.setStyleSheet, "")
        self.window.resize(900, 600)
        self.window.show()
        QTest.qWaitForWindowExposed(self.window)
        self.view = self.window.ui.Alert_tableView

    def sort_table_by_time(self):
        """Reorders the table's rows (07:30 first) without touching self.alarms."""
        self.window.table_model.sort(0, Qt.SortOrder.AscendingOrder)
        self.assertEqual(self.window.table_model.index(0, 0).data(), "07:30")
        self.assertEqual(self.window.alarms, [self.gym, self.wake_up])

    def test_each_row_finds_its_alarm(self):
        self.assertIs(self.window._alarm_at_row(0), self.gym)
        self.assertIs(self.window._alarm_at_row(1), self.wake_up)
        self.sort_table_by_time()
        self.assertIs(self.window._alarm_at_row(0), self.wake_up)
        self.assertIs(self.window._alarm_at_row(1), self.gym)

    def test_delete_removes_the_alarm_shown_in_the_selected_row(self):
        self.sort_table_by_time()
        self.view.selectRow(0)  # 07:30 Wake up

        self.window.delete_alarm()

        self.assertEqual(self.window.alarms, [self.gym])
        self.assertEqual(self.saves, 1)

    def test_edit_loads_the_alarm_shown_in_the_selected_row(self):
        self.sort_table_by_time()
        self.view.selectRow(0)

        self.window.handle_edit_alarm()

        self.assertEqual(self.window.editing_alarm_id, self.wake_up.id)
        self.assertEqual(self.window.ui.Name_lineEdit.text(), "Wake up")
        self.assertEqual(self.window.ui.Alert_timeEdit.time().toString("HH:mm"), "07:30")

    def test_status_toggle_changes_the_alarm_shown_in_its_row(self):
        self.sort_table_by_time()
        cell = self.view.visualRect(self.window.table_model.index(0, 2))
        toggle = main.StatusIconDelegate.toggle_rect(cell).center()

        QTest.mouseClick(self.view.viewport(), Qt.MouseButton.LeftButton, pos=toggle)

        self.assertFalse(self.wake_up.is_active)
        self.assertTrue(self.gym.is_active)
        self.assertEqual(self.saves, 1)

    def test_space_changes_the_alarm_shown_in_the_selected_row(self):
        self.sort_table_by_time()
        self.view.selectRow(0)

        QApplication.sendEvent(
            self.view,
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, " "),
        )

        self.assertFalse(self.wake_up.is_active)
        self.assertTrue(self.gym.is_active)

    def test_row_whose_alarm_is_gone_does_nothing(self):
        # The list changed after the table was drawn
        self.window.alarms.remove(self.gym)
        self.view.selectRow(0)  # Still shows Gym

        self.window.delete_alarm()
        self.window.handle_edit_alarm()

        self.assertEqual(self.window.alarms, [self.wake_up])
        self.assertIsNone(self.window.editing_alarm_id)
        self.assertEqual(self.saves, 0)


if __name__ == "__main__":
    unittest.main()
