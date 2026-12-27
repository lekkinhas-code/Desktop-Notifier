"""Checks the alarms once a minute, inside the app's own process.

The scheduler only decides which alarms are due. The main window reacts to
alarm_triggered by showing the notification, playing the sound and saving.
Because the window owns the one and only alarm list, nothing else ever
writes the alarms file at the same time.
"""

import ctypes
import os
import time
from datetime import datetime, timedelta, timezone

from PyQt6.QtCore import QObject, QTimer, Qt, pyqtSignal

# Alarms found more than this long after their time (e.g. the PC slept through
# them) are skipped, so waking the PC doesn't set off a pile of old alarms
MISSED_ALARM_GRACE = timedelta(minutes=30)

# An alarm found this late is reported as missed rather than on time. Checks
# normally run within a second of the alarm's minute, so this leaves plenty of
# room for a timer that runs a few seconds late.
MISSED_ALARM_THRESHOLD = timedelta(seconds=30)

# Normal time between two checks
CHECK_INTERVAL = timedelta(minutes=1)


def read_time_zone():
    """
    Makes Python use the PC's current time zone, and returns what identifies it.

    Python reads the time zone only once, when it first needs the local time,
    so a change made while the app runs (travelling with "Set time zone
    automatically", or changing it in Settings) would otherwise be missed
    until a restart. On Windows time.tzset() doesn't exist, so the C runtime
    Python uses (ucrtbase) is asked to read it again directly.

    Returns (standard offset from UTC in seconds, standard time name), which
    changes with the time zone but not with daylight saving time. Returns None
    if the time zone couldn't be read; the local time is then as before.
    """
    try:
        if os.name == "nt":
            crt = ctypes.CDLL("ucrtbase")
            crt._tzset()
            offset = ctypes.c_long()
            name = ctypes.create_string_buffer(64)
            name_size = ctypes.c_size_t()
            if crt._get_timezone(ctypes.byref(offset)) or crt._get_tzname(
                ctypes.byref(name_size), name, len(name), 0
            ):
                return None
            return offset.value, name.value
        time.tzset()
        return time.timezone, time.tzname[0]
    except (OSError, AttributeError):
        return None


def _log(message):
    """
    Prints a scheduler message, dropping it if printing fails.

    Printing can fail, e.g. on an emoji in an alarm name when the output goes
    to a file that uses the Windows code page. Logging must never stop an
    alarm from going off, or the checks from running.
    """
    try:
        print(message)
    except (OSError, ValueError):  # UnicodeEncodeError is a ValueError
        pass


class AlarmScheduler(QObject):
    """Emits alarm_triggered for each alarm that is due, checking at the start of every minute."""

    # Emitted with the Alarm object that should go off now, and whether it's
    # going off late because it was missed
    alarm_triggered = pyqtSignal(object, bool)

    def __init__(self, get_alarms, parent=None):
        """
        :param get_alarms: Function returning the current list of Alarm objects.
            A function (not the list itself) so the scheduler always sees the
            latest list, even if the window replaces it.
        :param parent: Qt parent, so the scheduler is cleaned up with it
        """
        super().__init__(parent)
        self._get_alarms = get_alarms
        # Time of the previous check (timezone-aware), so each check covers
        # everything since then. None until the first check.
        self._last_check = None
        # The PC's time zone at the previous check (see read_time_zone)
        self._last_time_zone = None

        # A single-shot timer, restarted after every check, so each check can
        # be aimed at the start of the next minute (like the old worker's sleep)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self.check_alarms)

    def start(self):
        """Checks right away, then at the start of every minute."""
        self.check_alarms()

    def stop(self):
        """Stops checking alarms."""
        self._timer.stop()

    def check_alarms(self, now=None, time_zone=None):
        """
        Emits alarm_triggered for every alarm due since the last check, then
        schedules the next check.

        :param now: timezone-aware datetime to check up to (defaults to now)
        :param time_zone: the PC's time zone at now, as read_time_zone()
            returns it (defaults to reading it)
        """
        # Read first, so now is in the time zone the PC uses now
        time_zone = read_time_zone() if time_zone is None else time_zone
        # Aware, so subtracting two checks gives the real time between them
        # even when the UTC offset changed for daylight saving time
        now = datetime.now().astimezone() if now is None else now
        try:
            for alarm, due, missed in self._due_alarms(now, time_zone):
                self._trigger(alarm, due, missed)
        except Exception as error:
            # A failed check must never stop the checks for good
            _log(f"[Scheduler] Error checking alarms: {error}")
        finally:
            self._last_check = now
            self._last_time_zone = time_zone
            self._schedule_next_check()

    def check_alarm_now(self, alarm, now=None):
        """
        Triggers one alarm right away if it's due in the minute that's running now.

        Call it after creating or changing an alarm. The regular checks run just
        after each minute starts, so an alarm set during its own minute (e.g. at
        10:15:30 for 10:15) would otherwise wait until its next day.

        :param now: timezone-aware datetime (defaults to now)
        """
        if now is None:
            read_time_zone()  # In case it changed since the last check
            now = datetime.now().astimezone()
        wall_now = now.replace(tzinfo=None)
        minute_start = wall_now.replace(second=0, microsecond=0) - timedelta(microseconds=1)
        try:
            due = alarm.occurrence_between(minute_start, wall_now)
        except Exception as error:
            _log(f"[Scheduler] Error checking alarm {getattr(alarm, 'title', alarm)!r}: {error}")
            return
        if due is not None:
            self._trigger(alarm, due, missed=False)

    def _trigger(self, alarm, due, missed):
        """Marks the alarm as fired for the day it was due and emits alarm_triggered."""
        # Mark the day it was due, so it fires only once for that day
        alarm.last_triggered_date = due.strftime("%Y-%m-%d")
        # Emit before logging, so nothing in the log can hold the alarm back
        self.alarm_triggered.emit(alarm, missed)
        label = " (missed)" if missed else ""
        _log(f"[Scheduler] Triggering alarm{label}: {alarm.title}")

    def _due_alarms(self, now, time_zone):
        """
        Returns (alarm, due, missed) for every alarm due in (last check, now].

        Alarm times are wall-clock times, so the window is compared in local
        wall-clock time. Usually it's the minute that just started. After
        sleep it covers the whole time the PC was asleep, but alarms more than
        MISSED_ALARM_GRACE late are skipped.
        When the clock jumps forward for daylight saving time (e.g. 01:00 to
        02:00) it covers the skipped hour, whose alarms go off at the jump.
        When the clock goes back, alarms in the repeated hour don't fire
        twice, since they already fired that day.
        When the time zone changes, the wall clock jumps too, by hours when
        travelling. Alarms skipped by that jump are late by however long ago
        their time was, as after sleep, so they don't all go off at once.
        """
        wall_now = now.replace(tzinfo=None)
        time_zone_changed = time_zone != self._last_time_zone
        this_minute = wall_now.replace(second=0, microsecond=0)
        # The window leaves out its start, so this one covers this minute
        this_minute_window_start = this_minute - timedelta(microseconds=1)
        if self._last_check is None:
            # First check: only the minute that's running now, like before
            window_start = this_minute_window_start
            real_gap = timedelta(0)
        else:
            # Always including the minute running now: after the clock went
            # back (time zone, daylight saving time) the last check can be
            # later on the wall clock than now
            window_start = min(self._last_check.replace(tzinfo=None), this_minute_window_start)
            # Real time since the last check. Both are converted to UTC first:
            # Python subtracts datetimes that share a tzinfo as wall-clock
            # times, ignoring the offset change.
            real_gap = now.astimezone(timezone.utc) - self._last_check.astimezone(timezone.utc)

        due_alarms = []
        for alarm in self._get_alarms():
            try:
                due = alarm.occurrence_between(window_start, wall_now)
            except Exception as error:
                # One broken alarm must never stop the others from firing
                _log(f"[Scheduler] Error checking alarm {getattr(alarm, 'title', alarm)!r}: {error}")
                continue
            if due is None:
                continue
            if time_zone_changed and self._last_check is not None:
                # As late as its time is before the minute running now, so
                # an alarm due in this minute is on time however far into
                # the minute the change was noticed
                lateness = max(timedelta(0), this_minute - due)
            else:
                # An alarm can only be late by however much this check is
                # overdue. So when the wall clock jumps forward an hour for
                # daylight saving time between two normal checks, the
                # skipped hour's alarms aren't late at all.
                lateness = max(timedelta(0), min(wall_now - due, real_gap - CHECK_INTERVAL))
            if lateness <= MISSED_ALARM_GRACE:
                due_alarms.append((alarm, due, lateness >= MISSED_ALARM_THRESHOLD))
        return due_alarms

    def _schedule_next_check(self):
        """Starts the timer so the next check happens just after the next minute begins."""
        now = datetime.now()
        # Milliseconds left in the current minute
        ms_to_next_minute = 60_000 - (now.second * 1000 + now.microsecond // 1000)

        # A tiny safety buffer (100 ms) ensures we actually cross the minute threshold
        # instead of waking up at 11:59:59.999 due to tiny system clock roundings.
        self._timer.start(ms_to_next_minute + 100)
