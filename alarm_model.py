"""Alarm data model used by the main window (main.py) and the scheduler (alarm_scheduler.py)."""

import uuid
from datetime import datetime, timedelta

# Full English day names, matching what strftime("%A") returns.
DEFAULT_DAYS = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]


def normalize_days(days):
    """
    Converts day names to the full names in DEFAULT_DAYS, in week order.

    Accepts any capitalisation and abbreviations of 3+ letters ("mon", "Tues.",
    "WEDNESDAY"). Unrecognised names are dropped. This repairs alarms saved by
    the old text field, which stored whatever was typed (e.g. "Mon").
    """
    cleaned = {str(day).strip().rstrip(".").lower() for day in days}
    return [
        full_name
        for full_name in DEFAULT_DAYS
        if any(
            len(name) >= 3 and full_name.lower().startswith(name) for name in cleaned
        )
    ]


class Alarm:
    """A single repeating alarm, stored on disk by alarm_storage."""

    def __init__(self, time_str, title, days=None, is_active=True):
        """
        Blueprint for a single alarm object.

        :param time_str: 24-hour time string in "HH:MM" format (e.g., "08:00")
        :param title: String title/message for the notification
        :param days: List of full day names (e.g., ["Monday", "Wednesday"]).
            If None, the alarm runs EVERY DAY.
        :param is_active: Boolean indicating if the alarm is currently turned on
        """
        self.id = str(uuid.uuid4())  # Unique ID for internal tracking
        self.time_str = time_str
        self.title = title
        self.is_active = is_active
        # Date ("YYYY-MM-DD") the alarm last fired for, so it fires once per day
        self.last_triggered_date = None

        self.days = DEFAULT_DAYS if days is None else days

    def occurrence_between(self, start, end):
        """
        Returns the latest time this alarm was due in the window (start, end],
        or None.

        Checking a window instead of only the current minute catches alarms
        whose minute was skipped: the PC was asleep at that time, or the clock
        jumped forward for daylight saving time.

        Returns None if the alarm is inactive, already fired on that day, or
        isn't set for that weekday.

        :param start: naive local datetime, exclusive
        :param end: naive local datetime, inclusive
        """
        if not self.is_active:
            return None

        alarm_time = datetime.strptime(self.time_str, "%H:%M").time()
        days = normalize_days(self.days)

        # Newest day first: after a long sleep only the latest one matters
        day = end.date()
        while day >= start.date():
            due = datetime.combine(day, alarm_time)
            if (
                start < due <= end
                and due.strftime("%A") in days
                and self.last_triggered_date != due.strftime("%Y-%m-%d")
            ):
                return due
            day -= timedelta(days=1)

        return None
