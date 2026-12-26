"""Reads and writes the alarm list on disk.

Only the main window calls these: it loads the alarms once at startup and
saves after every change.
"""

import os
import pickle
import tempfile

from app_paths import ALARMS_FILE


def load_alarms(default=None):
    """
    Loads the saved list of Alarm objects.

    :param default: List to fall back on if the file is missing, unreadable or
        doesn't contain a list. A copy is returned so the caller's list isn't shared.
    """
    if default is None:
        default = []

    if not os.path.exists(ALARMS_FILE):
        return list(default)

    try:
        with open(ALARMS_FILE, "rb") as file:
            loaded_alarms = pickle.load(file)
    except Exception as error:
        print(f"Storage error: {error}")
        return list(default)

    return loaded_alarms if isinstance(loaded_alarms, list) else list(default)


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
        os.replace(temp_path, ALARMS_FILE)
    except BaseException:
        try:
            os.remove(temp_path)
        except OSError:
            pass
        raise
