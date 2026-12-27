"""Check the single-instance lock with real Windows mutexes under a test-only name.

A second Python process plays the second copy of the app. The lock check
itself never shows the "already running" message (that's the caller's job,
see test_show_running_window.py), and these tests check that it doesn't.
"""

import os
import subprocess
import sys
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import main

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SECOND_COPY = """
import sys
import main
main.SINGLE_INSTANCE_MUTEX_NAME = sys.argv[1]
main._show_already_running_message = lambda: print("message shown")
print("started" if main.acquire_single_instance_lock() else "refused")
"""


@unittest.skipUnless(main.IS_WINDOWS, "the lock is a Windows mutex")
class SingleInstanceLockTests(unittest.TestCase):
    def setUp(self):
        self.messages = 0

        def count_message():
            self.messages += 1

        name = f"Local\\DesktopNotifier_Test_{uuid.uuid4()}"
        for patcher in (
            patch.object(main, "SINGLE_INSTANCE_MUTEX_NAME", name),
            patch.object(main, "_show_already_running_message", count_message),
            patch.object(main, "_APP_MUTEX_HANDLE", None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.release_lock)

    def release_lock(self):
        if main._APP_MUTEX_HANDLE:
            main._load_kernel32().CloseHandle(main._APP_MUTEX_HANDLE)
            main._APP_MUTEX_HANDLE = None

    def run_second_copy(self):
        """Runs the lock check in another process and returns the lines it printed."""
        result = subprocess.run(
            [sys.executable, "-c", SECOND_COPY, main.SINGLE_INSTANCE_MUTEX_NAME],
            cwd=PROJECT_DIR,
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_first_copy_gets_the_lock(self):
        self.assertTrue(main.acquire_single_instance_lock())
        self.assertTrue(main._APP_MUTEX_HANDLE)
        self.assertEqual(self.messages, 0)

    def test_second_copy_is_refused(self):
        self.assertTrue(main.acquire_single_instance_lock())
        self.assertEqual(self.run_second_copy(), ["refused"])

    def test_lock_is_free_again_after_the_first_copy_exits(self):
        self.assertTrue(main.acquire_single_instance_lock())
        self.release_lock()  # What Windows does when the first copy exits
        self.assertEqual(self.run_second_copy(), ["started"])

    def test_already_running_is_detected_even_if_the_error_code_is_overwritten(self):
        self.assertTrue(main.acquire_single_instance_lock())
        real_kernel32 = main._load_kernel32()

        def create_mutex_then_overwrite_error(*args):
            handle = real_kernel32.CreateMutexW(*args)
            # Any other Windows call (by Python or ctypes) can reset the error code
            main.ctypes.windll.kernel32.SetLastError(0)
            return handle

        fake_kernel32 = SimpleNamespace(
            CreateMutexW=create_mutex_then_overwrite_error,
            CloseHandle=real_kernel32.CloseHandle,
        )
        with patch.object(main, "_load_kernel32", return_value=fake_kernel32), patch.object(
            main, "_APP_MUTEX_HANDLE", main._APP_MUTEX_HANDLE
        ):
            self.assertFalse(main.acquire_single_instance_lock())
        self.assertEqual(self.messages, 0)

    def test_handles_are_declared_as_windows_handles(self):
        kernel32 = main._load_kernel32()
        self.assertIs(kernel32.CreateMutexW.restype, main.wintypes.HANDLE)
        self.assertEqual(kernel32.CloseHandle.argtypes, (main.wintypes.HANDLE,))

    def fail_create_mutex(self, error):
        fake_kernel32 = SimpleNamespace(CreateMutexW=lambda *args: None, CloseHandle=None)
        with patch.object(main, "_load_kernel32", return_value=fake_kernel32), patch.object(
            main.ctypes, "get_last_error", return_value=error
        ):
            return main.acquire_single_instance_lock()

    def test_access_denied_means_another_copy_is_running(self):
        self.assertFalse(self.fail_create_mutex(main.ERROR_ACCESS_DENIED))
        self.assertEqual(self.messages, 0)

    def test_other_failures_start_the_app_anyway(self):
        ERROR_INVALID_HANDLE = 6
        self.assertTrue(self.fail_create_mutex(ERROR_INVALID_HANDLE))
        self.assertEqual(self.messages, 0)
        self.assertIsNone(main._APP_MUTEX_HANDLE)


class LockSettingsTests(unittest.TestCase):
    def test_lock_is_per_windows_session(self):
        # "Global\" would make another signed-in Windows user see "already running"
        self.assertTrue(main.SINGLE_INSTANCE_MUTEX_NAME.startswith("Local\\"))

    def test_other_platforms_always_start(self):
        with patch.object(main, "IS_WINDOWS", False):
            self.assertTrue(main.acquire_single_instance_lock())


if __name__ == "__main__":
    unittest.main()
