"""Check that run_tests.py hides the app's own output unless asked to show it.

The last tests start run_tests.py itself, on a single test that prints
"GUI minimized to system tray..." three times, and look at what it shows.
"""

import os
import subprocess
import sys
import unittest

import run_tests

# A test that passes and makes the app print, three times
NOISY_TEST = "test_later_closes_dont_show_it_again"
APP_MESSAGE = "GUI minimized to system tray"


class ParseOptionsTests(unittest.TestCase):
    def test_output_is_hidden_by_default(self):
        self.assertEqual(run_tests.parse_options([]), ([], True))

    def test_unittest_options_are_passed_on(self):
        self.assertEqual(
            run_tests.parse_options(["-v", "-k", "storage", "-f"]),
            (["-v", "-k", "storage", "-f"], True),
        )

    def test_show_output_turns_hiding_off(self):
        self.assertEqual(
            run_tests.parse_options(["--show-output", "-v"]), (["-v"], False)
        )

    def test_old_buffer_options_still_work(self):
        # unittest would refuse them, since hiding is already switched on
        for option in ("-b", "--buffer"):
            with self.subTest(option=option):
                self.assertEqual(
                    run_tests.parse_options([option, "-k", "storage"]),
                    (["-k", "storage"], True),
                )


class RunTestsOutputTests(unittest.TestCase):
    def run_tests(self, *options):
        """Runs run_tests.py on NOISY_TEST and returns everything it printed."""
        result = subprocess.run(
            [sys.executable, run_tests.__file__, "-k", NOISY_TEST, *options],
            capture_output=True,
            text=True,
            timeout=120,
            # The project's own run, not one inherited from this test run
            env={key: value for key, value in os.environ.items() if key != "QT_QPA_PLATFORM"},
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("Ran 1 test", output)
        return output

    def test_passing_run_shows_just_the_summary(self):
        output = self.run_tests()
        self.assertNotIn(APP_MESSAGE, output)

    def test_old_b_option_still_runs(self):
        output = self.run_tests("-b")
        self.assertNotIn(APP_MESSAGE, output)

    def test_show_output_shows_what_the_app_printed(self):
        output = self.run_tests("--show-output")
        self.assertEqual(output.count(APP_MESSAGE), 3)


if __name__ == "__main__":
    unittest.main()
