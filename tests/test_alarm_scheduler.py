"""Check that an alarm set or turned on during its own minute goes off right
away, and that alarms follow the PC's time zone when it changes while the
app runs.

The scheduler tests use fixed times, apart from the time zone tests that
change the TZ variable, which use the real clock. The window tests build the
real main window off-screen with the real clock; the settings file, saving,
the sound and tray notifications are replaced.
"""

import io
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QTime
from PyQt6.QtWidgets import QApplication

import main
from tests.qt_helpers import delete_now
from alarm_model import Alarm
from alarm_scheduler import AlarmScheduler, read_time_zone

LOCAL = datetime.now().astimezone().tzinfo


def at(hour, minute, second=0, microsecond=0):
    """A timezone-aware time on Monday 28 December 2026."""
    return datetime(2026, 12, 28, hour, minute, second, microsecond, tzinfo=LOCAL)


def at_offset(hours, day, hour, minute, second=0, microsecond=0):
    """A time in December 2026, in a zone that's this many hours ahead of UTC."""
    return datetime(
        2026, 12, day, hour, minute, second, microsecond,
        tzinfo=timezone(timedelta(hours=hours)),
    )


def wait_if_a_minute_is_about_to_end():
    """Tests that use the real clock mustn't start in a minute's last 2 seconds."""
    if datetime.now().second >= 58:
        time.sleep(60 - datetime.now().second + 0.2)


def cp1252_output():
    """Output like the app's when it goes to a file: the Windows code page, which has no emoji."""
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", newline="\n")


class FailingOutput(io.StringIO):
    """Output whose every write fails, like a pipe that was closed."""

    def write(self, text):
        raise OSError("The pipe has been ended")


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


class UnencodableOutputTests(SchedulerTestCase):
    """Alarm names the output can't encode never stop alarms (#59).

    The output is only swapped in around the checks: unittest reports
    failures through sys.stdout when run_tests.py hides output.
    """

    def setUp(self):
        super().setUp()
        self.output = cp1252_output()

    def check(self, now):
        with patch("sys.stdout", self.output):
            self.scheduler.check_alarms(now)

    def logged(self):
        self.output.flush()
        return self.output.buffer.getvalue().decode("cp1252")

    def test_every_alarm_due_in_the_minute_goes_off(self):
        # The issue's steps: an emoji alarm, and others due in the same minute after it
        self.alarms.extend([
            Alarm("10:15", "Take medicine \U0001f48a"),
            Alarm("10:15", "Water the plants \U0001fab4"),
            Alarm("10:15", "Stretch"),
        ])

        self.check(at(10, 15, 0, 100_000))

        self.assertEqual(self.fired, [
            ("Take medicine \U0001f48a", False),
            ("Water the plants \U0001fab4", False),
            ("Stretch", False),
        ])
        for alarm in self.alarms:
            self.assertEqual(alarm.last_triggered_date, "2026-12-28")

    def test_names_the_output_can_encode_are_still_logged(self):
        self.alarms.extend([Alarm("10:15", "Take medicine \U0001f48a"), Alarm("10:15", "Stretch")])

        self.check(at(10, 15, 0, 100_000))

        self.assertIn("[Scheduler] Triggering alarm: Stretch", self.logged())

    def test_a_missed_alarm_goes_off(self):
        self.check(at(10, 0, 0, 100_000))
        self.alarms.append(Alarm("10:15", "Take medicine \U0001f48a"))

        # The PC slept through 10:15 and wakes at 10:20
        self.check(at(10, 20, 0, 100_000))

        self.assertEqual(self.fired, [("Take medicine \U0001f48a", True)])

    def test_an_alarm_set_during_its_own_minute_goes_off(self):
        alarm = Alarm("10:15", "Take medicine \U0001f48a")
        self.alarms.append(alarm)

        with patch("sys.stdout", self.output):
            self.scheduler.check_alarm_now(alarm, at(10, 15, 30))

        self.assertEqual(self.fired, [("Take medicine \U0001f48a", False)])

    def test_a_broken_alarm_with_an_emoji_name_doesnt_stop_the_others(self):
        broken = Alarm("10:15", "Broken \U0001f48a")
        broken.occurrence_between = lambda start, end: 1 / 0
        self.alarms.extend([broken, Alarm("10:15", "Stretch")])

        self.check(at(10, 15, 0, 100_000))

        self.assertEqual(self.fired, [("Stretch", False)])

    def test_alarms_go_off_when_every_write_fails(self):
        self.output = FailingOutput()
        self.alarms.extend([Alarm("10:15", "Take medicine"), Alarm("10:15", "Stretch")])

        self.check(at(10, 15, 0, 100_000))

        self.assertEqual(self.fired, [("Take medicine", False), ("Stretch", False)])

    def test_the_checks_carry_on(self):
        self.alarms.append(Alarm("10:15", "Take medicine \U0001f48a"))

        self.check(at(10, 15, 0, 100_000))

        self.assertTrue(self.scheduler._timer.isActive())


class TimeZoneJumpTests(SchedulerTestCase):
    """The wall clock jumping for daylight saving time or a new time zone (#78).

    Times are fixed, and so is the time zone each check is told the PC uses.
    Every check is a normal one, a minute after the one before.
    """

    def setUp(self):
        super().setUp()
        self.alarms.extend([
            Alarm("11:00", "11:00"),
            Alarm("15:00", "15:00"),
            Alarm("18:20", "18:20"),
            Alarm("18:45", "18:45"),
            Alarm("19:01", "19:01"),
        ])

    def test_moving_to_a_zone_9_hours_ahead_doesnt_ring_every_skipped_alarm(self):
        # 10:00 in Lisbon, then a minute later 19:01 in Tokyo
        self.scheduler.check_alarms(at_offset(0, 28, 10, 0, 0, 100_000), "Lisbon")
        self.scheduler.check_alarms(at_offset(9, 28, 19, 1, 0, 100_000), "Tokyo")

        # Due hours ago, or more than 30 minutes ago, they're skipped; due 16
        # minutes ago it's missed; due now it rings on time
        self.assertEqual(self.fired, [("18:45", True), ("19:01", False)])

    def test_moving_to_a_zone_9_hours_behind_rings_alarms_at_their_new_time(self):
        alarm = Alarm("10:01", "Lisbon morning")
        self.alarms[:] = [alarm]
        # 19:00 in Tokyo, then a minute later 10:01 in Lisbon: the wall clock
        # goes back, and the alarm is due in the first minute after the change
        self.scheduler.check_alarms(at_offset(9, 28, 19, 0, 0, 100_000), "Tokyo")
        self.scheduler.check_alarms(at_offset(0, 28, 10, 1, 0, 100_000), "Lisbon")
        self.scheduler.check_alarms(at_offset(0, 28, 10, 2, 0, 100_000), "Lisbon")

        self.assertEqual(self.fired, [("Lisbon morning", False)])

    def test_the_hour_skipped_for_daylight_saving_time_still_rings_at_the_jump(self):
        self.alarms[:] = [Alarm("01:30", "Skipped hour")]
        # 00:59 in winter time, then a minute later 02:00 in summer time
        self.scheduler.check_alarms(at_offset(0, 28, 0, 59, 0, 100_000), "Lisbon")
        self.scheduler.check_alarms(at_offset(1, 28, 2, 0, 0, 100_000), "Lisbon")

        self.assertEqual(self.fired, [("Skipped hour", False)])

    def test_the_hour_repeated_for_daylight_saving_time_doesnt_ring_twice(self):
        self.alarms[:] = [Alarm("01:30", "Repeated hour")]
        for offset, hour, minute in ((1, 1, 29), (1, 1, 30), (1, 1, 59), (0, 1, 0), (0, 1, 30)):
            self.scheduler.check_alarms(
                at_offset(offset, 28, hour, minute, 0, 100_000), "Lisbon"
            )

        self.assertEqual(self.fired, [("Repeated hour", False)])

    def test_a_pc_that_slept_and_woke_in_another_zone_still_gets_its_missed_alarm(self):
        # Asleep at 10:00 in Lisbon, awake 12 hours later at 07:00 in Tokyo
        self.alarms[:] = [Alarm("06:50", "Breakfast"), Alarm("05:00", "Too late")]
        self.scheduler.check_alarms(at_offset(0, 28, 10, 0, 0, 100_000), "Lisbon")
        self.scheduler.check_alarms(at_offset(9, 29, 7, 0, 0, 100_000), "Tokyo")

        self.assertEqual(self.fired, [("Breakfast", True)])


class TimeZoneChangeTests(SchedulerTestCase):
    """The scheduler uses the time zone the PC uses now, not the one it started with (#78).

    The time zone is changed with the TZ variable, which the C runtime reads
    in the same place as the Windows setting, so the PC's own isn't touched.
    """

    def setUp(self):
        super().setUp()
        old_tz = os.environ.get("TZ")
        self.addCleanup(self.restore_tz, old_tz)
        wait_if_a_minute_is_about_to_end()
        os.environ["TZ"] = "UTC0"
        read_time_zone()

    @staticmethod
    def restore_tz(old_tz):
        if old_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old_tz
        read_time_zone()

    @staticmethod
    def now_in_tokyo():
        """The time on the wall clock in Tokyo right now, as "HH:MM"."""
        return datetime.now(timezone(timedelta(hours=9))).strftime("%H:%M")

    def test_read_time_zone_tells_zones_apart(self):
        utc = read_time_zone()
        os.environ["TZ"] = "JST-9"

        self.assertNotEqual(read_time_zone(), utc)
        self.assertEqual(datetime.now().astimezone().utcoffset(), timedelta(hours=9))

    def test_an_alarm_rings_at_its_time_in_the_new_zone(self):
        self.scheduler.check_alarms()
        alarm = Alarm(self.now_in_tokyo(), "Tokyo")
        self.alarms.append(alarm)
        os.environ["TZ"] = "JST-9"  # The PC moves to Tokyo time

        self.scheduler.check_alarms()

        self.assertEqual(self.fired, [("Tokyo", False)])

    def test_an_alarm_for_the_old_zones_time_stays_quiet(self):
        self.scheduler.check_alarms()
        os.environ["TZ"] = "JST-9"
        self.alarms.append(Alarm(datetime.now(timezone.utc).strftime("%H:%M"), "UTC"))

        self.scheduler.check_alarms()

        self.assertEqual(self.fired, [])

    def test_an_alarm_created_for_now_in_the_new_zone_rings_at_once(self):
        self.scheduler.check_alarms()
        os.environ["TZ"] = "JST-9"
        alarm = Alarm(self.now_in_tokyo(), "Tokyo")

        self.scheduler.check_alarm_now(alarm)

        self.assertEqual(self.fired, [("Tokyo", False)])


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

        # These use the real clock
        wait_if_a_minute_is_about_to_end()

        self.window = main.MainWindow()
        self.addCleanup(delete_now, self.window)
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

    def test_creating_an_emoji_alarm_for_now_with_unencodable_output_rings(self):
        # The issue's steps: this used to close the app
        with patch("sys.stdout", cp1252_output()):
            self.save_form("Take medicine \U0001f48a", self.window.ui.Alert_timeEdit.time())

        self.assertEqual(self.fired, ["Take medicine \U0001f48a"])

    def test_creating_an_alarm_for_another_time_stays_quiet(self):
        self.save_form("Later", QTime.currentTime().addSecs(2 * 3600))
        self.assertEqual(self.fired, [])

    def test_editing_an_alarm_to_the_current_minute_rings_at_once(self):
        self.save_form("Gym", QTime.currentTime().addSecs(2 * 3600))
        self.window.ui.Alert_tableView.selectRow(0)
        self.window.handle_edit_alarm()

        self.save_form("Gym", QTime.currentTime())

        self.assertEqual(self.fired, ["Gym"])

    # --- Editing an alarm in the minute it rang (#44) ---

    def ring_then_edit(self):
        """Creates an alarm that rings right away, then opens it for editing."""
        self.save_form("Standup", QTime.currentTime())
        self.assertEqual(self.fired, ["Standup"])
        self.window.ui.Alert_tableView.selectRow(0)
        self.window.handle_edit_alarm()
        return self.window.alarms[0]

    def test_renaming_it_doesnt_ring_again(self):
        # The issue's steps
        self.ring_then_edit()
        self.window.ui.Name_lineEdit.setText("Team standup")
        self.window.handle_save_clicked()

        self.assertEqual(self.fired, ["Standup"])

    def test_saving_it_unchanged_doesnt_ring_again(self):
        self.ring_then_edit()
        self.window.handle_save_clicked()
        self.assertEqual(self.fired, ["Standup"])

    def test_changing_its_days_doesnt_ring_again(self):
        alarm = self.ring_then_edit()
        today = datetime.now().strftime("%A")
        other_day = next(day for day in main.DEFAULT_DAYS if day != today)
        self.window.day_buttons[other_day].setChecked(False)

        self.window.handle_save_clicked()

        self.assertNotIn(other_day, alarm.days)
        self.assertEqual(self.fired, ["Standup"])

    def test_moving_it_to_another_time_lets_it_ring_again_today(self):
        alarm = self.ring_then_edit()
        new_time = QTime.currentTime().addSecs(3600)
        self.window.ui.Alert_timeEdit.setTime(new_time)
        self.window.handle_save_clicked()

        self.assertIsNone(alarm.last_triggered_date)
        # When the new time comes round today, it rings
        at_new_time = datetime.now().astimezone().replace(
            hour=new_time.hour(), minute=new_time.minute(), second=30
        )
        self.window.scheduler.check_alarm_now(alarm, at_new_time)
        self.assertEqual(self.fired, ["Standup", "Standup"])


    # --- Turning an alarm on during its minute (#79) ---

    def add_alarm_to_table(self, form_time, is_active):
        """Puts an alarm in the list and the table, as if it had been saved earlier."""
        alarm = Alarm(form_time.toString("HH:mm"), "Medicine", is_active=is_active)
        self.window.alarms.append(alarm)
        self.window.update_table_display()
        self.window.ui.Alert_tableView.selectRow(0)
        return alarm

    def test_turning_an_alarm_on_during_its_minute_rings_at_once(self):
        # The issue's steps: off at the start of its minute, then turned back on
        alarm = self.add_alarm_to_table(QTime.currentTime(), is_active=False)
        self.window.scheduler.check_alarms()  # The regular check, while it's off
        self.assertEqual(self.fired, [])

        self.window.toggle_selected_alarm()  # The Status toggle, or Space

        self.assertTrue(alarm.is_active)
        self.assertEqual(self.fired, ["Medicine"])
        self.window.scheduler.check_alarms()  # The next regular check
        self.assertEqual(self.fired, ["Medicine"])

    def test_turning_an_alarm_off_during_its_minute_stays_quiet(self):
        alarm = self.add_alarm_to_table(QTime.currentTime(), is_active=True)

        self.window.toggle_selected_alarm()

        self.assertFalse(alarm.is_active)
        self.assertEqual(self.fired, [])

    def test_turning_it_off_and_on_again_after_it_rang_doesnt_ring_again(self):
        self.add_alarm_to_table(QTime.currentTime(), is_active=True)
        self.window.scheduler.check_alarms()  # Rings at the start of its minute
        self.assertEqual(self.fired, ["Medicine"])

        self.window.toggle_selected_alarm()  # Off
        self.window.toggle_selected_alarm()  # And on again

        self.assertEqual(self.fired, ["Medicine"])

    def test_turning_on_an_alarm_for_another_time_stays_quiet(self):
        self.add_alarm_to_table(QTime.currentTime().addSecs(2 * 3600), is_active=False)

        self.window.toggle_selected_alarm()

        self.assertEqual(self.fired, [])


if __name__ == "__main__":
    unittest.main()
