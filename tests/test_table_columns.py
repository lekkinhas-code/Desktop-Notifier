"""Check the alarm table's columns: names get the room, toggles stay in view (#61).

Builds the real main window off-screen with a few alarms, in the app's theme.
The alarm and settings files and the scheduler are replaced, so nothing on
disk changes. The off-screen platform has no real fonts and draws every
character as a box, so the checks don't depend on how wide a name really is.
"""

import os
import tempfile
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent
from PyQt6.QtGui import QHelpEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QStyleOptionViewItem

import main
from tests.qt_helpers import delete_now
from alarm_model import Alarm

SHORT_NAME = "Read"
LONG_NAME = "Call the dentist to book the six-month check-up and ask about the bill"
NAMES = ["Morning workout", "Take medicine \U0001f48a", LONG_NAME, SHORT_NAME]
NAME, TIME, STATUS = 1, 0, 2


class TableColumnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)

        def some_alarms(window):
            window.alarms = [Alarm("07:30", name) for name in NAMES]
            window.update_table_display()

        for patcher in (
            patch.object(main, "SETTINGS_FILE", os.path.join(temp_dir.name, "settings.ini")),
            patch.object(main.MainWindow, "save_alarms", lambda window: True),
            patch.object(main.MainWindow, "_start_scheduler", lambda window: None),
            patch.object(main.MainWindow, "load_alarms", some_alarms),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.window = main.MainWindow()
        self.addCleanup(delete_now, self.window)
        self.addCleanup(self.app.setStyleSheet, "")
        self.view = self.window.ui.Alert_tableView
        self.show_at(900, 620)  # The window's starting size

    def show_at(self, width, height):
        self.window.resize(width, height)
        self.window.show()
        QTest.qWaitForWindowExposed(self.window)
        # The columns follow the table's new width a moment later
        for _ in range(100):
            QTest.qWait(10)
            if sum(self.column_widths()) == self.header_width():
                break

    def show_at_smallest_size(self):
        minimum = self.window.minimumSize()
        self.show_at(minimum.width(), minimum.height())
        self.assertEqual(self.window.width(), minimum.width())

    def column_widths(self):
        return [self.view.columnWidth(column) for column in range(3)]

    def header_width(self):
        """The width the columns share: the header's, inside its margins."""
        return self.view.horizontalHeader().viewport().width()

    def needed_width(self, column):
        """What a column needs for its header and cells."""
        return max(
            self.view.horizontalHeader().sectionSizeHint(column),
            self.view.sizeHintForColumn(column),
        )

    def is_cut_off(self, row, column):
        index = self.view.model().index(row, column)
        option = QStyleOptionViewItem()
        self.view.initViewItemOption(option)
        option.rect = self.view.visualRect(index)
        return main.FullTextTooltipDelegate().is_cut_off(option, index)

    def hover(self, row, column):
        """Sends the table the tooltip event that resting the mouse on a cell sends."""
        center = self.view.visualRect(self.view.model().index(row, column)).center()
        viewport = self.view.viewport()
        event = QHelpEvent(QEvent.Type.ToolTip, center, viewport.mapToGlobal(center))
        with patch.object(main.QToolTip, "showText") as show_text, patch.object(
            main.QToolTip, "hideText"
        ):
            QApplication.sendEvent(viewport, event)
        return [call.args[1] for call in show_text.call_args_list]

    # --- Column widths ---

    def test_the_name_takes_all_the_spare_width(self):
        # The issue: Status took the spare width, cutting names off next to it
        self.assertEqual(self.view.columnWidth(TIME), self.needed_width(TIME))
        self.assertEqual(self.view.columnWidth(STATUS), self.needed_width(STATUS))
        self.assertEqual(
            self.view.columnWidth(NAME),
            self.header_width() - self.needed_width(TIME) - self.needed_width(STATUS),
        )

    def test_times_are_never_cut_off(self):
        for size in ((900, 620), None):
            if size is None:
                self.show_at_smallest_size()
            for row in range(len(NAMES)):
                self.assertFalse(self.is_cut_off(row, TIME))

    def test_the_status_column_fits_the_toggle(self):
        self.assertGreaterEqual(
            self.view.columnWidth(STATUS), main.StatusIconDelegate.TOGGLE_WIDTH
        )
        # And no more than it needs, leaving the rest to the name
        self.assertLess(self.view.columnWidth(STATUS), self.view.columnWidth(NAME))

    def test_toggles_stay_in_view_at_the_smallest_size(self):
        # The issue's steps: they used to be pushed behind a horizontal scrollbar
        self.show_at_smallest_size()

        self.assertFalse(self.view.horizontalScrollBar().isVisible())
        toggle = main.StatusIconDelegate.toggle_rect(
            self.view.visualRect(self.view.model().index(0, STATUS))
        )
        self.assertTrue(self.view.viewport().rect().contains(toggle))

    def test_widths_follow_the_window(self):
        time_width, name_width, status_width = self.column_widths()
        self.show_at(1200, 620)

        self.assertGreater(self.view.columnWidth(NAME), name_width)
        self.assertEqual(self.view.columnWidth(TIME), time_width)
        self.assertEqual(self.view.columnWidth(STATUS), status_width)
        self.assertEqual(sum(self.column_widths()), self.header_width())

    # --- Tooltips ---

    def test_a_cut_off_name_shows_in_full_as_a_tooltip(self):
        row = NAMES.index(LONG_NAME)
        self.assertTrue(self.is_cut_off(row, NAME))

        self.assertEqual(self.hover(row, NAME), [LONG_NAME])

    def test_a_name_that_fits_shows_no_tooltip(self):
        row = NAMES.index(SHORT_NAME)
        self.assertFalse(self.is_cut_off(row, NAME))

        self.assertEqual(self.hover(row, NAME), [])

    def test_at_the_smallest_size_only_cut_off_names_show_a_tooltip(self):
        self.show_at_smallest_size()

        cut_off = [name for row, name in enumerate(NAMES) if self.is_cut_off(row, NAME)]
        self.assertIn(LONG_NAME, cut_off)
        for row, name in enumerate(NAMES):
            with self.subTest(name=name):
                expected = [name] if name in cut_off else []
                self.assertEqual(self.hover(row, NAME), expected)


if __name__ == "__main__":
    unittest.main()
