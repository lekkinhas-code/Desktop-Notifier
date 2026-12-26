"""Check that saving alarms never leaves a truncated file behind, using a temporary folder."""

import os
import pickle
import tempfile
import unittest
from unittest.mock import patch

import alarm_storage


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

    def test_save_then_load_round_trip(self):
        alarm_storage.save_alarms(["07:00 wake up", "18:30 gym"])
        self.assertEqual(alarm_storage.load_alarms(), ["07:00 wake up", "18:30 gym"])
        self.assertEqual(self.leftover_files(), [])

    def test_crash_while_writing_keeps_previous_alarms(self):
        alarm_storage.save_alarms(["07:00 wake up"])

        def write_partly_then_crash(alarms, file):
            file.write(b"\x80\x04partial")
            raise OSError("disk full")

        with patch.object(alarm_storage.pickle, "dump", side_effect=write_partly_then_crash):
            with self.assertRaises(OSError):
                alarm_storage.save_alarms(["new list that never finished saving"])

        self.assertEqual(alarm_storage.load_alarms(), ["07:00 wake up"])
        self.assertEqual(self.leftover_files(), [])

    def test_failed_replace_keeps_previous_alarms(self):
        alarm_storage.save_alarms(["07:00 wake up"])

        with patch.object(alarm_storage.os, "replace", side_effect=PermissionError("file in use")):
            with self.assertRaises(PermissionError):
                alarm_storage.save_alarms(["18:30 gym"])

        with open(self.alarms_file, "rb") as file:
            self.assertEqual(pickle.load(file), ["07:00 wake up"])
        self.assertEqual(self.leftover_files(), [])


if __name__ == "__main__":
    unittest.main()
