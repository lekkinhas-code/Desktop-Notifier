"""Check that starting the app again brings up the running copy's window.

The running copy is played by this test process, listening under a test-only
name, so a real Desktop Notifier running on the PC is never contacted. A
second Python process plays the new launch. No message box is shown: the
"already running" message is replaced.
"""

import os
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget

import main
from tests.qt_helpers import delete_now

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The new launch: what main.py does when the lock says another copy is running
NEW_LAUNCH = """
import sys
import main
main.SINGLE_INSTANCE_MUTEX_NAME = sys.argv[1]
main.show_window_server_name = lambda: sys.argv[2]
main._show_already_running_message = lambda: print("message shown")
if main.acquire_single_instance_lock():
    print("started")
else:
    main.hand_over_to_running_copy()
    print("exited")
"""


def no_saved_alarms(window):
    window.alarms = []
    window.update_table_display()


class ShowRunningWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.server_name = f"DesktopNotifier_Test_{uuid.uuid4()}"
        self.parent = QWidget()
        self.addCleanup(delete_now, self.parent)
        self.show_requests = 0

    def count_show_request(self):
        self.show_requests += 1

    def start_server(self, on_show=None):
        server = main.start_show_window_server(
            on_show or self.count_show_request, self.parent, self.server_name
        )
        self.assertIsNotNone(server)
        return server

    def run_in_new_process(self, code, *args):
        """
        Runs code in another Python process while this one keeps answering
        requests, and returns the lines it printed.
        """
        process = subprocess.Popen(
            [sys.executable, "-c", code, *args],
            cwd=PROJECT_DIR,
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 60
        while process.poll() is None and time.monotonic() < deadline:
            QTest.qWait(20)  # Lets the server here handle the request
        if process.poll() is None:
            process.kill()
        stdout, stderr = process.communicate()
        self.assertEqual(process.returncode, 0, stderr)
        return stdout.splitlines()

    def ask_from_new_process(self, name=None):
        """Sends a "show your window" request from another process; returns its answer."""
        code = "import sys, main; print(main.ask_running_copy_to_show_window(sys.argv[1]))"
        return self.run_in_new_process(code, name or self.server_name) == ["True"]

    # --- The request ---

    def test_running_copy_shows_its_window(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        with (
            patch.object(main, "SETTINGS_FILE", os.path.join(temp_dir.name, "settings.ini")),
            patch.object(main.MainWindow, "save_alarms", lambda window: True),
            patch.object(main.MainWindow, "_start_scheduler", lambda window: None),
            patch.object(main.MainWindow, "load_alarms", no_saved_alarms),
        ):
            window = main.MainWindow()
        self.addCleanup(delete_now, window)
        self.addCleanup(self.app.setStyleSheet, "")
        window.hide()  # Closed to the tray
        self.start_server(window.show_window)

        self.assertTrue(self.ask_from_new_process())

        self.assertTrue(window.isVisible())

    def test_every_launch_asks_again(self):
        self.start_server()

        self.assertTrue(self.ask_from_new_process())
        self.assertTrue(self.ask_from_new_process())

        self.assertEqual(self.show_requests, 2)

    def test_nothing_running_means_no_answer(self):
        started = time.monotonic()
        self.assertFalse(main.ask_running_copy_to_show_window(self.server_name))
        self.assertLess(time.monotonic() - started, 1)  # No waiting for a timeout

    def test_running_copy_that_doesnt_answer_means_no_answer(self):
        # e.g. an older version, or a copy too busy to reply
        silent = QLocalServer(self.parent)
        self.assertTrue(silent.listen(self.server_name))

        self.assertFalse(
            main.ask_running_copy_to_show_window(self.server_name, timeout_ms=300)
        )

    def test_other_requests_are_ignored(self):
        self.start_server()
        socket = QLocalSocket(self.parent)
        socket.connectToServer(self.server_name)
        self.assertTrue(socket.waitForConnected(1000))

        socket.write(b"hello\n")
        deadline = time.monotonic() + 5
        while socket.state() != QLocalSocket.LocalSocketState.UnconnectedState:
            self.assertLess(time.monotonic(), deadline)
            QTest.qWait(20)

        self.assertEqual(self.show_requests, 0)

    # --- What a new launch does ---

    @unittest.skipUnless(main.IS_WINDOWS, "the lock is a Windows mutex")
    def test_new_launch_brings_up_the_running_copy_and_exits(self):
        self.hold_test_lock()
        self.start_server()

        lines = self.run_in_new_process(NEW_LAUNCH, main.SINGLE_INSTANCE_MUTEX_NAME, self.server_name)

        self.assertEqual(lines, ["exited"])  # No "already running" message
        self.assertEqual(self.show_requests, 1)

    @unittest.skipUnless(main.IS_WINDOWS, "the lock is a Windows mutex")
    def test_new_launch_shows_the_message_if_nothing_answers(self):
        self.hold_test_lock()  # Running, but not listening (e.g. an older version)

        lines = self.run_in_new_process(NEW_LAUNCH, main.SINGLE_INSTANCE_MUTEX_NAME, self.server_name)

        self.assertEqual(lines, ["message shown", "exited"])

    def hold_test_lock(self):
        """Takes the single-instance lock under a test-only name, as a running copy."""
        name = f"Local\\DesktopNotifier_Test_{uuid.uuid4()}"
        for patcher in (
            patch.object(main, "SINGLE_INSTANCE_MUTEX_NAME", name),
            patch.object(main, "_APP_MUTEX_HANDLE", None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.assertTrue(main.acquire_single_instance_lock())
        self.addCleanup(main._load_kernel32().CloseHandle, main._APP_MUTEX_HANDLE)

    def test_hand_over_shows_the_message_only_when_needed(self):
        for answered, messages in ((True, 0), (False, 1)):
            with (
                self.subTest(answered=answered),
                patch.object(main, "ask_running_copy_to_show_window", return_value=answered),
                patch.object(main, "_show_already_running_message") as message,
            ):
                main.hand_over_to_running_copy()
                self.assertEqual(message.call_count, messages)


class ServerNameTests(unittest.TestCase):
    @unittest.skipUnless(main.IS_WINDOWS, "Windows sessions")
    def test_name_is_per_windows_session(self):
        # Pipe names are shared by every session, so another signed-in user's
        # copy must listen under a different name
        session_id = main.wintypes.DWORD()
        self.assertTrue(
            main.ctypes.windll.kernel32.ProcessIdToSessionId(
                os.getpid(), main.ctypes.byref(session_id)
            )
        )
        self.assertEqual(
            main.show_window_server_name(),
            f"{main.SHOW_WINDOW_SERVER_PREFIX}_{session_id.value}",
        )


if __name__ == "__main__":
    unittest.main()
