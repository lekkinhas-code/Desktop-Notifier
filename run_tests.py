"""Runs every test in the tests folder.

Usage, from any folder:
    python run_tests.py              all tests, one dot per test
    python run_tests.py -v           all tests, one line per test
    python run_tests.py -k storage   only tests whose name contains "storage"

Any other unittest option (e.g. -f to stop at the first failure) is passed on.
The exit code is 0 when every test passes, so it can be used in scripts.
"""

import os
import sys
import unittest

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
TESTS_DIR = os.path.join(PROJECT_DIR, "tests")


if __name__ == "__main__":
    # The tests never show a window, even the ones that build the real one
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    unittest.main(
        module=None,
        argv=[sys.argv[0], "discover", "-s", TESTS_DIR, "-t", PROJECT_DIR, *sys.argv[1:]],
    )
