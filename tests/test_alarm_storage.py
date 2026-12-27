"""Check saving and loading the alarm file, using a temporary folder.

Saving must never leave a truncated file behind, and a file that can't be read
must be kept instead of being overwritten by the next save.
"""

import os
import pickle
import tempfile
import unittest
from unittest.mock import patch

import alarm_storage
from alarm_model import Alarm


def titles(alarms):
    return [alarm.title for alarm in alarms]


class AlarmStorageTests(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.folder = os.path.join(temp_dir.name, "Alarms")
        self.alarms_file = os.path.join(self.folder, "alarms.pkl")
        file_patch = patch.object(alarm_storage, "ALARMS_FILE", self.alarms_file)
        file_patch.start()
        self.addCleanup(file_patch.stop)

    def leftover_files(self):
        return sorted(name for name in os.listdir(self.folder) if name != "alarms.pkl")

    # --- Saving ---

    def test_nothing_saved_yet_loads_no_alarms(self):
        self.assertEqual(alarm_storage.load_alarms(), [])

    def test_save_then_load_round_trip(self):
        alarm_storage.save_alarms([Alarm("07:00", "Wake up"), Alarm("18:30", "Gym")])
        self.assertEqual(titles(alarm_storage.load_alarms()), ["Wake up", "Gym"])
        self.assertEqual(self.leftover_files(), [])

    def test_crash_while_writing_keeps_previous_alarms(self):
        alarm_storage.save_alarms([Alarm("07:00", "Wake up")])

        def write_partly_then_crash(alarms, file):
            file.write(b"\x80\x04partial")
            raise OSError("disk full")

        with patch.object(alarm_storage.pickle, "dump", side_effect=write_partly_then_crash):
            with self.assertRaises(OSError):
                alarm_storage.save_alarms([Alarm("18:30", "Never finished saving")])

        self.assertEqual(titles(alarm_storage.load_alarms()), ["Wake up"])
        self.assertEqual(self.leftover_files(), [])

    def test_failed_replace_keeps_previous_alarms(self):
        alarm_storage.save_alarms([Alarm("07:00", "Wake up")])

        with patch.object(
            alarm_storage.os, "replace", side_effect=PermissionError("file in use")
        ) as replace, patch.object(alarm_storage.time, "sleep"):
            with self.assertRaises(PermissionError):
                alarm_storage.save_alarms([Alarm("18:30", "Gym")])

        self.assertEqual(replace.call_count, alarm_storage.REPLACE_ATTEMPTS)
        with open(self.alarms_file, "rb") as file:
            self.assertEqual(titles(pickle.load(file)), ["Wake up"])
        self.assertEqual(self.leftover_files(), [])

    # --- File locked by another program ---

    def test_brief_lock_is_retried_until_it_clears(self):
        alarm_storage.save_alarms([Alarm("07:00", "Wake up")])
        real_replace = os.replace
        failures = [PermissionError("in use"), PermissionError("in use")]

        def replace_after_two_failures(source, target):
            if failures:
                raise failures.pop()
            real_replace(source, target)

        with patch.object(alarm_storage.os, "replace", side_effect=replace_after_two_failures), patch.object(
            alarm_storage.time, "sleep"
        ) as sleep:
            alarm_storage.save_alarms([Alarm("18:30", "Gym")])

        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(titles(alarm_storage.load_alarms()), ["Gym"])
        self.assertEqual(self.leftover_files(), [])

    @unittest.skipUnless(os.name == "nt", "Windows refuses to replace a file that's open")
    def test_real_lock_released_during_the_retries(self):
        alarm_storage.save_alarms([Alarm("07:00", "Wake up")])
        reader = open(self.alarms_file, "rb")  # Like an antivirus scanning the file
        self.addCleanup(reader.close)

        # The other program lets go while the save waits between attempts
        with patch.object(alarm_storage.time, "sleep", side_effect=lambda seconds: reader.close()):
            alarm_storage.save_alarms([Alarm("18:30", "Gym")])

        self.assertEqual(titles(alarm_storage.load_alarms()), ["Gym"])

    @unittest.skipUnless(os.name == "nt", "Windows refuses to replace a file that's open")
    def test_real_lock_that_stays_gives_up_and_keeps_the_old_file(self):
        alarm_storage.save_alarms([Alarm("07:00", "Wake up")])
        reader = open(self.alarms_file, "rb")
        self.addCleanup(reader.close)

        with patch.object(alarm_storage.time, "sleep"):
            with self.assertRaises(PermissionError):
                alarm_storage.save_alarms([Alarm("18:30", "Gym")])

        reader.close()
        self.assertEqual(titles(alarm_storage.load_alarms()), ["Wake up"])
        self.assertEqual(self.leftover_files(), [])

    def test_other_errors_are_not_retried(self):
        with patch.object(alarm_storage.os, "replace", side_effect=OSError("disk error")) as replace:
            with self.assertRaises(OSError):
                alarm_storage.save_alarms([Alarm("07:00", "Wake up")])
        self.assertEqual(replace.call_count, 1)

    # --- Unreadable file ---

    def write_file(self, data):
        os.makedirs(self.folder, exist_ok=True)
        with open(self.alarms_file, "wb") as file:
            file.write(data)

    def assert_moved_aside(self, original_bytes):
        """Loads, expecting the file to be moved aside unchanged. Returns the backup path."""
        with self.assertRaises(alarm_storage.UnreadableAlarmsFile) as raised:
            alarm_storage.load_alarms()

        backup_path = raised.exception.backup_path
        self.assertIsNotNone(backup_path)
        self.assertFalse(os.path.exists(self.alarms_file))
        self.assertTrue(os.path.basename(backup_path).startswith("alarms.pkl.unreadable-"))
        with open(backup_path, "rb") as file:
            self.assertEqual(file.read(), original_bytes)
        return backup_path

    def test_damaged_file_is_moved_aside(self):
        self.write_file(b"not a pickle at all")
        self.assert_moved_aside(b"not a pickle at all")

    def test_file_from_a_version_with_a_moved_alarm_class_is_moved_aside(self):
        alarm_storage.save_alarms([Alarm("07:00", "Wake up")])
        with open(self.alarms_file, "rb") as file:
            data = file.read().replace(b"alarm_model", b"old_model_x")
        self.write_file(data)

        self.assert_moved_aside(data)

    def test_file_without_a_list_of_alarms_is_moved_aside(self):
        for content in ({"alarms": []}, ["07:00 wake up"]):
            with self.subTest(content=content):
                data = pickle.dumps(content)
                self.write_file(data)
                self.assert_moved_aside(data)

    def test_next_save_leaves_the_moved_file_alone(self):
        self.write_file(b"damaged")
        backup_path = self.assert_moved_aside(b"damaged")

        alarm_storage.save_alarms([Alarm("21:00", "Read")])

        self.assertEqual(titles(alarm_storage.load_alarms()), ["Read"])
        with open(backup_path, "rb") as file:
            self.assertEqual(file.read(), b"damaged")

    def test_each_unreadable_file_gets_its_own_backup(self):
        backups = set()
        for data in (b"first", b"second"):
            self.write_file(data)
            backups.add(self.assert_moved_aside(data))
        self.assertEqual(len(backups), 2)

    def test_file_that_cant_be_moved_stays_in_place(self):
        self.write_file(b"damaged")

        with patch.object(alarm_storage.os, "rename", side_effect=PermissionError("in use")):
            with self.assertRaises(alarm_storage.UnreadableAlarmsFile) as raised:
                alarm_storage.load_alarms()

        self.assertIsNone(raised.exception.backup_path)
        with open(self.alarms_file, "rb") as file:
            self.assertEqual(file.read(), b"damaged")


if __name__ == "__main__":
    unittest.main()
