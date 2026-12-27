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

    def test_new_alarm_form_starts_from_current_time(self):
        window = self.make_hidden_window()
        window.ui.Alert_timeEdit.setTime(QTime(3, 0))

        with patch.object(main.QTime, "currentTime", return_value=QTime(14, 45)):
            window.on_tray_icon_activated(QSystemTrayIcon.ActivationReason.DoubleClick)

        self.assertEqual(window.ui.Alert_timeEdit.time().toString("HH:mm"), "14:45")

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
