"""Runs every test in the tests folder.

Usage, from any folder:
    python run_tests.py                 all tests, one dot per test
    python run_tests.py -v              all tests, one line per test
    python run_tests.py -k storage      only tests whose name contains "storage"
    python run_tests.py --show-output   also show what the app prints

What the app prints while it's tested (e.g. "[Scheduler] Triggering
alarm: ...") is hidden for passing tests, so a passing run shows just the
summary. A failing test's output is still shown with its failure.

Any other unittest option (e.g. -f to stop at the first failure) is passed on.
The exit code is 0 when every test passes, so it can be used in scripts.
"""

import os
import sys
import unittest

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
TESTS_DIR = os.path.join(PROJECT_DIR, "tests")

SHOW_OUTPUT_OPTION = "--show-output"
# unittest's own option for hiding the output, which is now the default.
# Still accepted, so older commands keep working.
BUFFER_OPTIONS = ("-b", "--buffer")


def parse_options(args):
    """
    Splits run_tests.py's own options from the ones for unittest.

    Returns (unittest_args, buffer). buffer is True unless --show-output is
    given. -b / --buffer are dropped: unittest refuses them once buffer is
    set, and they ask for what is already the default.
    """
    buffer = SHOW_OUTPUT_OPTION not in args
    unittest_args = [
        arg for arg in args if arg != SHOW_OUTPUT_OPTION and arg not in BUFFER_OPTIONS
    ]
    return unittest_args, buffer


if __name__ == "__main__":
    # The tests never show a window, even the ones that build the real one
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    unittest_args, buffer = parse_options(sys.argv[1:])
    unittest.main(
        module=None,
        argv=[sys.argv[0], "discover", "-s", TESTS_DIR, "-t", PROJECT_DIR, *unittest_args],
        buffer=buffer,
    )
