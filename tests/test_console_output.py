"""Check that the app's console output can never fail.

When the output goes to a file or a pipe, Python writes it in the Windows code
page, which has no emoji (#59). The streams here are made the same way.
Under pythonw there is no output at all, and sys.stderr is None (#65).
"""

import io
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import main


def cp1252_output():
    """Output like the app's when it goes to a file."""
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", newline="\n")


def written(stream):
    stream.flush()
    return stream.buffer.getvalue().decode("cp1252")


class FailingOutput(io.StringIO):
    """Output whose every write fails, like a pipe that was closed."""

    def write(self, text):
        raise OSError("The pipe has been ended")


PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Runs in a separate Python with no error output, as under pythonw: installs
# the app's message filter, sends a real Qt warning and reports if it survived
PYTHONW_SCRIPT = """
import sys
sys.stderr = None
from PyQt6.QtCore import qInstallMessageHandler, qWarning
import main
qInstallMessageHandler(main.qt_message_filter)
qWarning("A Qt warning")
print("survived")
"""


class MakeConsoleOutputSafeTests(unittest.TestCase):
    # The streams are only swapped in around what the tests do: unittest
    # reports failures through sys.stdout when run_tests.py hides output

    def setUp(self):
        self.stdout = cp1252_output()
        self.stderr = cp1252_output()

    def app_output(self):
        return patch.multiple("sys", stdout=self.stdout, stderr=self.stderr)

    def test_printing_an_emoji_fails_without_it(self):
        # Shows the streams here behave like the app's
        with self.app_output(), self.assertRaises(UnicodeEncodeError):
            print("Take medicine \U0001f48a")

    def test_emoji_are_printed_as_escapes(self):
        with self.app_output():
            main.make_console_output_safe()
            print("Take medicine \U0001f48a")

        self.assertEqual(written(self.stdout), "Take medicine \\U0001f48a\n")

    def test_errors_are_written_the_same_way(self):
        with self.app_output():
            main.make_console_output_safe()
            main.qt_message_filter(None, None, "Can't open \U0001f48a.wav")

        self.assertEqual(written(self.stderr), "Can't open \\U0001f48a.wav\n")

    def test_text_it_can_encode_is_unchanged(self):
        with self.app_output():
            main.make_console_output_safe()
            print("Caf\u00e9 at 10:15")

        self.assertEqual(written(self.stdout), "Caf\u00e9 at 10:15\n")

    def test_missing_streams_are_left_alone(self):
        # As under pythonw
        with patch.multiple("sys", stdout=None, stderr=None):
            main.make_console_output_safe()

    def test_streams_that_cant_be_reconfigured_are_left_alone(self):
        # e.g. when something has replaced them with a StringIO
        with patch.multiple("sys", stdout=io.StringIO(), stderr=io.StringIO()):
            main.make_console_output_safe()



class QtMessageFilterTests(unittest.TestCase):
    """Qt messages that can't be written never close the app (#65)."""

    def test_messages_are_written_to_the_error_output(self):
        stderr = io.StringIO()
        with patch("sys.stderr", stderr):
            main.qt_message_filter(None, None, "A Qt warning")

        self.assertEqual(stderr.getvalue(), "A Qt warning\n")

    def test_the_font_size_warning_is_hidden(self):
        stderr = io.StringIO()
        with patch("sys.stderr", stderr):
            main.qt_message_filter(None, None, "QFont::setPointSize: Point size <= 0 (-1)")

        self.assertEqual(stderr.getvalue(), "")

    def test_a_message_with_no_error_output_is_dropped(self):
        # As under pythonw
        with patch("sys.stderr", None):
            main.qt_message_filter(None, None, "A Qt warning")

    def test_a_message_that_cant_be_written_is_dropped(self):
        with patch("sys.stderr", FailingOutput()):
            main.qt_message_filter(None, None, "A Qt warning")

    def test_a_qt_warning_with_no_error_output_doesnt_close_the_app(self):
        # The issue's steps: PyQt6 closes the app if the message filter raises
        result = subprocess.run(
            [sys.executable, "-c", PYTHONW_SCRIPT],
            cwd=PROJECT_DIR,
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            capture_output=True,
            text=True,
            timeout=60,
        )

        self.assertEqual((result.returncode, result.stdout.strip()), (0, "survived"))


if __name__ == "__main__":
    unittest.main()
