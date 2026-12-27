"""Reads and writes the alarm list on disk.

Only the main window calls these: it loads the alarms once at startup and
saves after every change.
"""

import os
import pickle
import tempfile
import time
from datetime import datetime

from alarm_model import Alarm
from app_paths import ALARMS_FILE

# On Windows, replacing the alarm file fails while another program (antivirus,
# backup, search indexing, OneDrive) has it open. Those locks are usually brief,
# so the swap is retried a few times before giving up.
REPLACE_ATTEMPTS = 5
REPLACE_RETRY_DELAY = 0.1  # Seconds between attempts


class UnreadableAlarmsFile(Exception):
    """
    The alarm file exists but couldn't be loaded.

    load_alarms() moves the file aside before raising this, so the next save
    can't overwrite the user's alarms.

    :ivar cause: The error that stopped the file from loading
    :ivar backup_path: Where the file was moved, or None if it couldn't be moved
        and is still at ALARMS_FILE
    """

    def __init__(self, cause, backup_path):
        super().__init__(f"Couldn't read {ALARMS_FILE}: {cause}")
        self.cause = cause
        self.backup_path = backup_path


def load_alarms():
    """
    Loads the saved list of Alarm objects, or [] if nothing has been saved yet.

    :raises UnreadableAlarmsFile: if the file exists but can't be loaded, e.g.
        it's damaged or was saved by a version whose Alarm class has since
        moved. The file is moved aside first (see the exception).
    """
    if not os.path.exists(ALARMS_FILE):
        return []

    try:
        with open(ALARMS_FILE, "rb") as file:
            loaded_alarms = pickle.load(file)
        if not isinstance(loaded_alarms, list) or not all(
            isinstance(alarm, Alarm) for alarm in loaded_alarms
        ):
            raise TypeError("the file doesn't contain a list of alarms")
    except Exception as error:
        raise UnreadableAlarmsFile(error, _move_aside(ALARMS_FILE)) from error

    return loaded_alarms


def _move_aside(path):
    """
    Renames a file to "<name>.unreadable-<date>-<time>" next to it.

    Returns the new path, or None if the file couldn't be renamed.
    """
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = f"{path}.unreadable-{stamp}"
    number = 2
    while os.path.exists(backup_path):
        backup_path = f"{path}.unreadable-{stamp}-{number}"
        number += 1

    try:
        # os.rename never replaces an existing file on Windows
        os.rename(path, backup_path)
    except OSError as error:
        print(f"Storage error: couldn't move {path} aside: {error}")
        return None
    return backup_path


def save_alarms(alarms):
    """
    Writes the full list of alarms to disk, creating the folder if needed.

    The list is written to a temporary file in the same folder, flushed to disk
    and then swapped in with os.replace(). If the app crashes or the computer
    loses power mid-save, the previous file is left untouched instead of being
    truncated. Errors are raised to the caller; any temporary file is removed.
    """
    folder = os.path.dirname(ALARMS_FILE)
    os.makedirs(folder, exist_ok=True)

    file_descriptor, temp_path = tempfile.mkstemp(
        dir=folder, prefix="alarms-", suffix=".pkl.tmp"
    )
    try:
        with os.fdopen(file_descriptor, "wb") as file:
            pickle.dump(alarms, file)
            file.flush()
            os.fsync(file.fileno())
        # Atomic on the same volume: readers see either the old or the new file
        _replace_with_retries(temp_path, ALARMS_FILE)
    except BaseException:
        try:
            os.remove(temp_path)
        except OSError:
            pass
        raise


def _replace_with_retries(source, target):
    """
    os.replace(source, target), retried while another program has target open.

    Raises the last PermissionError if it's still locked after REPLACE_ATTEMPTS.
    """
    for attempt in range(1, REPLACE_ATTEMPTS + 1):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS:
                raise
            time.sleep(REPLACE_RETRY_DELAY)
