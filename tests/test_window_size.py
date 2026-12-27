"""Check that the window can't be made too small for its contents (#72).

Builds the real main window off-screen, in the app's theme. The alarm and
settings files and the scheduler are replaced, so nothing on disk changes.
"""

import os
import tempfile
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import main
from tests.qt_helpers import delete_now

# The smallest size UI/menu.ui allows
DESIGNED_MINIMUM = (720, 480)


class WindowSizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        for patcher in (
            patch.object(main, "SETTINGS_FILE", os.path.join(temp_dir.name, "settings.ini")),
            patch.object(main.MainWindow, "save_alarms", lambda window: True),
            patch.object(main.MainWindow, "_start_scheduler", lambda window: None),
            patch.object(main.MainWindow, "load_alarms", lambda window: None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.window = main.MainWindow()
        self.addCleanup(delete_now, self.window)
        self.addCleanup(self.app.setStyleSheet, "")
        self.window.show()
        QTest.qWaitForWindowExposed(self.window)

    def shrink_as_far_as_possible(self):
        """Resizes the window to the size menu.ui allows, as dragging its corner would."""
        self.window.resize(*DESIGNED_MINIMUM)
        QTest.qWait(50)

    def form_rows(self):
        """The form's rows from top to bottom, as (name, widget)."""
        ui = self.window.ui
        first_day = self.window.day_buttons["Monday"]
        return [
            ("name label", ui.Name_label),
            ("name field", ui.Name_lineEdit),
            ("time label", ui.Time_label),
            ("time field", ui.Alert_timeEdit),
            ("days label", ui.Days_label),
            ("day buttons", first_day),
            ("days summary", ui.DaysSummary_label),
            ("create button", ui.Create_pushButton),
        ]

    def assert_form_isnt_squeezed(self):
        ui = self.window.ui
        spacing = ui.formLayout.spacing()
        rows = self.form_rows()
        for (above_name, above), (below_name, below) in zip(rows, rows[1:]):
            with self.subTest(between=f"{above_name} and {below_name}"):
                gap = below.geometry().top() - above.geometry().bottom() - 1
                self.assertGreaterEqual(gap, spacing)
        # The button keeps the card's padding below it
        bottom_padding = ui.formFrame.height() - ui.Create_pushButton.geometry().bottom() - 1
        self.assertGreaterEqual(bottom_padding, ui.formLayout.contentsMargins().bottom())

    def test_the_window_cant_be_smaller_than_its_contents_need(self):
        self.shrink_as_far_as_possible()

        needed = self.window.minimumSizeHint()
        self.assertGreaterEqual(self.window.height(), needed.height())
        self.assertGreaterEqual(self.window.width(), needed.width())

    def test_the_designed_minimum_still_applies(self):
        minimum = self.window.minimumSize()

        self.assertGreaterEqual(minimum.width(), DESIGNED_MINIMUM[0])
        self.assertGreaterEqual(minimum.height(), DESIGNED_MINIMUM[1])

    def test_the_form_keeps_its_spacing_at_the_smallest_size(self):
        # The issue's steps: labels touched the fields above them, and the
        # button sat on the card's bottom edge
        self.shrink_as_far_as_possible()

        self.assert_form_isnt_squeezed()

    def test_the_form_keeps_its_spacing_while_editing(self):
        self.window.alarms = [main.Alarm("13:15", "Lunch", days=["Monday", "Friday"])]
        self.window.update_table_display()
        self.window.ui.Alert_tableView.selectRow(0)
        self.window.handle_edit_alarm()

        self.shrink_as_far_as_possible()

        self.assert_form_isnt_squeezed()

    def test_the_form_keeps_its_spacing_after_a_theme_change(self):
        combo = self.window.ui.Theme_comboBox
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                combo.setCurrentIndex(combo.findData(theme))
                self.shrink_as_far_as_possible()

                self.assert_form_isnt_squeezed()

    def test_a_bigger_window_isnt_affected(self):
        self.window.resize(900, 620)  # The starting size
        QTest.qWait(50)

        self.assertEqual((self.window.width(), self.window.height()), (900, 620))


if __name__ == "__main__":
    unittest.main()
