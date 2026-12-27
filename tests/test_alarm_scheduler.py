"""Check that an alarm set during its own minute goes off right away.

The scheduler tests use fixed times. The window tests build the real main
window off-screen with the real clock; the settings file, saving, the sound
and tray notifications are replaced.
"""

import os
import tempfile
import time
import unittest
from datetime import datetime
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QTime
from PyQt6.QtWidgets import QApplication

import main
from alarm_model import Alarm
from alarm_scheduler import AlarmScheduler

LOCAL = datetime.now().astimezone().tzinfo


def at(hour, minute, second=0, microsecond=0):
    """A timezone-aware time on Monday 28 December 2026."""
    return datetime(2026, 12, 28, hour, minute, second, microsecond, tzinfo=LOCAL)


class SchedulerTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.alarms = []
        self.fired = []
        self.scheduler = AlarmScheduler(lambda: self.alarms)
        self.addCleanup(self.scheduler.stop)
        self.scheduler.alarm_triggered.connect(
            lambda alarm, missed: self.fired.append((alarm.title, missed))
        )


class CheckAlarmNowTests(SchedulerTestCase):
    def test_alarm_added_during_its_minute_goes_off_at_once_and_only_once(self):
        # The issue's steps: a check at 10:15:00.1, then a 10:15 alarm added at 10:15:30
        self.scheduler.check_alarms(at(10, 15, 0, 100_000))
        alarm = Alarm("10:15", "Test")
        self.alarms.append(alarm)

        self.scheduler.check_alarm_now(alarm, at(10, 15, 30))
        self.assertEqual(self.fired, [("Test", False)])
        self.assertEqual(alarm.last_triggered_date, "2026-12-28")

        self.scheduler.check_alarms(at(10, 16, 0, 100_000))
        self.scheduler.check_alarms(at(10, 17, 0, 100_000))
        self.assertEqual(self.fired, [("Test", False)])

    def test_alarm_added_just_before_the_regular_check_fires_once(self):
        alarm = Alarm("10:15", "Test")
        self.alarms.append(alarm)

        self.scheduler.check_alarm_now(alarm, at(10, 15, 0, 50_000))
        self.scheduler.check_alarms(at(10, 15, 0, 100_000))

        self.assertEqual(self.fired, [("Test", False)])

    def test_alarm_for_an_earlier_minute_waits_for_its_next_day(self):
        self.scheduler.check_alarm_now(Alarm("10:14", "Test"), at(10, 15, 30))
        self.assertEqual(self.fired, [])

    def test_alarm_for_a_later_minute_waits_for_its_regular_check(self):
        alarm = Alarm("10:16", "Test")
        self.alarms.append(alarm)
        self.scheduler.check_alarms(at(10, 15, 0, 100_000))

        self.scheduler.check_alarm_now(alarm, at(10, 15, 30))
        self.assertEqual(self.fired, [])

        self.scheduler.check_alarms(at(10, 16, 0, 100_000))
        self.assertEqual(self.fired, [("Test", False)])

    def test_alarms_that_shouldnt_ring_today_stay_quiet(self):
        inactive = Alarm("10:15", "Off", is_active=False)
        other_day = Alarm("10:15", "Weekend", days=["Saturday", "Sunday"])
        already_fired = Alarm("10:15", "Done")
        already_fired.last_triggered_date = "2026-12-28"

        for alarm in (inactive, other_day, already_fired):
            self.scheduler.check_alarm_now(alarm, at(10, 15, 30))

        self.assertEqual(self.fired, [])


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        for patcher in (
            patch.object(main, "SETTINGS_FILE", os.path.join(temp_dir.name, "settings.ini")),
            patch.object(main.MainWindow, "_start_scheduler", lambda window: None),
            patch.object(main.MainWindow, "load_alarms", lambda window: None),
            patch.object(main.MainWindow, "save_alarms", lambda window: True),
            patch.object(main.MainWindow, "_play_alarm_sound", lambda window: None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.app.setStyleSheet, "")

        # These use the real clock: don't start in a minute's last 2 seconds
        if datetime.now().second >= 58:
            time.sleep(60 - datetime.now().second + 0.2)

        self.window = main.MainWindow()
        self.addCleanup(self.window.deleteLater)
        self.window.tray_icon.showMessage = lambda *args: None
        self.fired = []
        self.window.scheduler.alarm_triggered.connect(
            lambda alarm, missed: self.fired.append(alarm.title)
        )

    def save_form(self, name, form_time):
        self.window.ui.Name_lineEdit.setText(name)
        self.window.ui.Alert_timeEdit.setTime(form_time)
        self.window.handle_save_clicked()

    def test_creating_an_alarm_with_the_forms_starting_time_rings_at_once(self):
        # The form starts at the current time, as when someone tries the app out
        self.save_form("Test", self.window.ui.Alert_timeEdit.time())

        self.assertEqual(self.fired, ["Test"])

        self.window.scheduler.check_alarms()  # The next regular check
        self.assertEqual(self.fired, ["Test"])

    def test_creating_an_alarm_for_another_time_stays_quiet(self):
        self.save_form("Later", QTime.currentTime().addSecs(2 * 3600))
        self.assertEqual(self.fired, [])

    def test_editing_an_alarm_to_the_current_minute_rings_at_once(self):
        self.save_form("Gym", QTime.currentTime().addSecs(2 * 3600))
        self.window.ui.Alert_tableView.selectRow(0)
        self.window.handle_edit_alarm()

        self.save_form("Gym", QTime.currentTime())

        self.assertEqual(self.fired, ["Gym"])


if __name__ == "__main__":
    unittest.main()
