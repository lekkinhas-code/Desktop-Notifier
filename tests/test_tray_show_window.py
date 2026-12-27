"""Check reopening the window from the tray, without showing anything or touching the alarm file."""

import os
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6 import sip
from PyQt6.QtCore import QTime
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

import main
from tests.qt_helpers import delete_now
from alarm_model import Alarm


def no_saved_alarms(window):
    window.alarms = []
    window.update_table_display()


@patch.object(main.MainWindow, "save_alarms", lambda window: None)
@patch.object(main.MainWindow, "_start_scheduler", lambda window: None)
@patch.object(main.MainWindow, "load_alarms", no_saved_alarms)
class ShowWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_hidden_window(self):
        window = main.MainWindow()
        self.addCleanup(delete_now, window)
        window.hide()  # As if closed to the tray
        return window

    def open_from_tray_menu(self, window):
        menu = window.tray_icon.contextMenu()
        open_action = next(a for a in menu.actions() if a.text() == "Open Notifier Menu")
        open_action.trigger()

    def start_editing(self, window, time_str):
        window.alarms = [Alarm(time_str, "Morning workout")]
        window.update_table_display()
        window.ui.Alert_tableView.selectRow(0)
        window.handle_edit_alarm()
        self.assertEqual(window.ui.Alert_timeEdit.time().toString("HH:mm"), time_str)

    def test_tray_menu_is_deleted_with_the_window(self):
        # A menu left behind would be freed by Python's garbage collector at
        # some random moment, which crashed Qt if it was in use just then
        window = main.MainWindow()
        menu = window.tray_icon.contextMenu()
        self.assertIs(menu.parent(), window)

        delete_now(window)

        self.assertTrue(sip.isdeleted(menu))

    def test_tray_icon_shows_the_apps_name_as_its_tooltip(self):
        # The issue (#73): resting the mouse on the icon showed nothing
        window = self.make_hidden_window()

        self.assertEqual(window.tray_icon.toolTip(), "Desktop Notifier")

    def test_tray_tooltip_stays_when_the_icon_follows_the_windows_theme(self):
        window = self.make_hidden_window()
        for taskbar_is_dark in (True, False):
            with self.subTest(taskbar_is_dark=taskbar_is_dark), patch.object(
                main.MainWindow, "is_dark_mode", return_value=taskbar_is_dark
            ):
                window.follow_windows_theme()

                self.assertEqual(window.tray_icon.toolTip(), "Desktop Notifier")

    def test_tray_menu_keeps_time_of_alarm_being_edited(self):
        window = self.make_hidden_window()
        self.start_editing(window, "07:30")

        self.open_from_tray_menu(window)

        self.assertEqual(window.ui.Alert_timeEdit.time().toString("HH:mm"), "07:30")
        self.assertTrue(window.isVisible())

    def test_double_click_keeps_time_of_alarm_being_edited(self):
        window = self.make_hidden_window()
        self.start_editing(window, "07:30")

        window.on_tray_icon_activated(QSystemTrayIcon.ActivationReason.DoubleClick)

        self.assertEqual(window.ui.Alert_timeEdit.time().toString("HH:mm"), "07:30")
        self.assertTrue(window.isVisible())

    # --- The new alarm form's time (#71) ---

    def make_hidden_window_at(self, hour, minute):
        """A window opened at hour:minute and then closed to the tray."""
        with self.clock_at(hour, minute):
            return self.make_hidden_window()

    def clock_at(self, hour, minute):
        return patch.object(main.QTime, "currentTime", return_value=QTime(hour, minute))

    def reopen_at(self, window, hour, minute):
        with self.clock_at(hour, minute):
            window.on_tray_icon_activated(QSystemTrayIcon.ActivationReason.DoubleClick)

    def form_time(self, window):
        return window.ui.Alert_timeEdit.time().toString("HH:mm")

    def test_an_untouched_form_starts_from_the_time_its_reopened(self):
        window = self.make_hidden_window_at(10, 0)

        self.reopen_at(window, 14, 45)

        self.assertEqual(self.form_time(window), "14:45")

    def test_a_time_picked_for_a_new_alarm_is_kept(self):
        # The issue's steps: a name and a time, closed to the tray before Create
        window = self.make_hidden_window_at(17, 18)
        window.ui.Name_lineEdit.setText("Gym")
        window.ui.Alert_timeEdit.setTime(QTime(18, 0))

        self.reopen_at(window, 17, 30)
        self.open_from_tray_menu(window)  # Both ways of reopening

        self.assertEqual(self.form_time(window), "18:00")
        self.assertEqual(window.ui.Name_lineEdit.text(), "Gym")

    def test_reopening_again_keeps_moving_an_untouched_time_forward(self):
        window = self.make_hidden_window_at(10, 0)
        self.reopen_at(window, 11, 0)
        window.hide()

        self.reopen_at(window, 12, 30)

        self.assertEqual(self.form_time(window), "12:30")

    def test_after_creating_an_alarm_the_form_moves_forward_again(self):
        window = self.make_hidden_window_at(10, 0)
        window.ui.Alert_timeEdit.setTime(QTime(18, 0))
        window.scheduler.check_alarm_now = lambda alarm: None
        with self.clock_at(10, 5):
            window.handle_save_clicked()  # Creates the alarm and clears the form
        window.hide()

        self.reopen_at(window, 14, 45)

        self.assertEqual([alarm.time_str for alarm in window.alarms], ["18:00"])
        self.assertEqual(self.form_time(window), "14:45")

    def test_after_cancelling_an_edit_the_form_moves_forward_again(self):
        window = self.make_hidden_window_at(10, 0)
        self.start_editing(window, "07:30")
        with self.clock_at(10, 5):
            window.handle_edit_alarm()  # "Cancel Edit"
        window.hide()

        self.reopen_at(window, 14, 45)

        self.assertEqual(self.form_time(window), "14:45")

    def test_changes_kept_after_the_edited_alarm_vanished_keep_their_time(self):
        # Updating an alarm that was deleted meanwhile keeps the form's values
        # as a new alarm (#17), time included
        window = self.make_hidden_window_at(10, 0)
        self.start_editing(window, "07:30")
        window.ui.Alert_timeEdit.setTime(QTime(6, 0))
        window.alarms = []
        with patch.object(main.QMessageBox, "warning"):
            window.handle_save_clicked()
        window.hide()

        self.reopen_at(window, 14, 45)

        self.assertIsNone(window.editing_alarm_id)
        self.assertEqual(self.form_time(window), "06:00")

    def test_both_ways_bring_the_window_to_the_front(self):
        for reopen in ("menu", "double-click"):
            with self.subTest(reopen=reopen):
                window = self.make_hidden_window()
                window.showMinimized()
                window.hide()
                with patch.object(window, "raise_") as raise_window, patch.object(
                    window, "activateWindow"
                ) as activate_window:
                    if reopen == "menu":
                        self.open_from_tray_menu(window)
                    else:
                        window.on_tray_icon_activated(
                            QSystemTrayIcon.ActivationReason.DoubleClick
                        )

                self.assertTrue(window.isVisible())
                self.assertFalse(window.isMinimized())
                raise_window.assert_called_once()
                activate_window.assert_called_once()

    def test_single_click_does_not_open_the_window(self):
        window = self.make_hidden_window()
        window.on_tray_icon_activated(QSystemTrayIcon.ActivationReason.Trigger)
        self.assertFalse(window.isVisible())


if __name__ == "__main__":
    unittest.main()
