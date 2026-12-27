"""Check that the app's console output can't fail on characters it can't encode (#59).

When the output goes to a file or a pipe, Python writes it in the Windows code
page, which has no emoji. The streams here are made the same way.
"""

import io
import os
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


if __name__ == "__main__":
    unittest.main()
