"""Check the Status toggle in the alarm table: what flips it, how often it saves, how it looks.

Builds the real main window off-screen with two alarms. The alarm and settings
files, the scheduler and the reaction to an alarm going off are replaced, so
nothing on disk changes.
"""

import os
import tempfile
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPoint, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import main
from tests.qt_helpers import delete_now
from alarm_model import Alarm

LEFT = Qt.MouseButton.LeftButton


class StatusToggleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.saves = 0

        def count_save(window):
            self.saves += 1

        def two_alarms(window):
            window.alarms = [Alarm("07:30", "Wake up"), Alarm("18:00", "Gym")]
            window.update_table_display()

        for patcher in (
            patch.object(main, "SETTINGS_FILE", os.path.join(temp_dir.name, "settings.ini")),
            patch.object(main.MainWindow, "save_alarms", count_save),
            patch.object(main.MainWindow, "_start_scheduler", lambda window: None),
            patch.object(main.MainWindow, "load_alarms", two_alarms),
            # Turning an alarm on during its minute rings it (#79): run at
            # 07:30, a test that turns "Wake up" back on mustn't show a real
            # notification or play the sound
            patch.object(main.MainWindow, "on_alarm_triggered", lambda window, alarm, missed: None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.window = main.MainWindow()
        self.addCleanup(delete_now, self.window)
        self.addCleanup(self.app.setStyleSheet, "")
        self.window.resize(900, 600)
        self.window.show()
        QTest.qWaitForWindowExposed(self.window)

        self.view = self.window.ui.Alert_tableView
        self.changes = 0

        def count_change(item):
            self.changes += 1

        self.window.table_model.itemChanged.connect(count_change)

    # --- Helpers ---

    def cell_rect(self, row, column):
        return self.view.visualRect(self.window.table_model.index(row, column))

    def toggle_center(self, row):
        return main.StatusIconDelegate.toggle_rect(self.cell_rect(row, 2)).center()

    def is_active(self, row):
        return self.window.alarms[row].is_active

    def assert_untouched(self):
        self.assertTrue(self.is_active(0))
        self.assertTrue(self.is_active(1))
        self.assertEqual(self.saves, 0)

    def press_space(self, auto_repeat=False):
        event = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier, " ", auto_repeat
        )
        QApplication.sendEvent(self.view, event)

    # --- Mouse ---

    def test_left_click_on_toggle_flips_it_and_saves_once(self):
        QTest.mouseClick(self.view.viewport(), LEFT, pos=self.toggle_center(0))

        self.assertFalse(self.is_active(0))
        self.assertTrue(self.is_active(1))
        self.assertEqual(self.saves, 1)
        self.assertEqual(self.changes, 1)

        QTest.mouseClick(self.view.viewport(), LEFT, pos=self.toggle_center(0))
        self.assertTrue(self.is_active(0))
        self.assertEqual(self.saves, 2)

    def test_right_and_middle_clicks_do_nothing(self):
        for button in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            QTest.mouseClick(self.view.viewport(), button, pos=self.toggle_center(0))
        self.assert_untouched()

    def test_click_elsewhere_in_the_status_cell_does_nothing(self):
        cell = self.cell_rect(0, 2)
        QTest.mouseClick(self.view.viewport(), LEFT, pos=QPoint(cell.left() + 3, cell.center().y()))
        self.assert_untouched()

    def test_drag_from_beside_the_toggle_onto_it_does_nothing(self):
        cell = self.cell_rect(0, 2)
        QTest.mousePress(self.view.viewport(), LEFT, pos=QPoint(cell.left() + 3, cell.center().y()))
        QTest.mouseRelease(self.view.viewport(), LEFT, pos=self.toggle_center(0))
        self.assert_untouched()

    # Qt only passes a release to the cell where the press happened, so these
    # already worked; they guard against that changing
    def test_drag_from_another_cell_onto_the_toggle_does_nothing(self):
        QTest.mousePress(self.view.viewport(), LEFT, pos=self.cell_rect(0, 0).center())
        QTest.mouseRelease(self.view.viewport(), LEFT, pos=self.toggle_center(0))
        self.assert_untouched()

    def test_drag_from_the_toggle_to_elsewhere_does_nothing(self):
        cell = self.cell_rect(0, 2)
        QTest.mousePress(self.view.viewport(), LEFT, pos=self.toggle_center(0))
        QTest.mouseRelease(self.view.viewport(), LEFT, pos=QPoint(cell.left() + 3, cell.center().y()))
        self.assert_untouched()

    def test_drag_from_one_toggle_to_another_does_nothing(self):
        QTest.mousePress(self.view.viewport(), LEFT, pos=self.toggle_center(0))
        QTest.mouseRelease(self.view.viewport(), LEFT, pos=self.toggle_center(1))
        self.assert_untouched()

    # --- Keyboard ---

    def test_space_flips_the_selected_alarm_and_saves_once(self):
        # Clicking the time selects the row, with the Time cell as the current one
        QTest.mouseClick(self.view.viewport(), LEFT, pos=self.cell_rect(1, 0).center())
        self.assertEqual(self.view.currentIndex().column(), 0)

        self.press_space()
        self.assertTrue(self.is_active(0))
        self.assertFalse(self.is_active(1))
        self.assertEqual(self.saves, 1)

        self.press_space(auto_repeat=True)  # Holding Space down
        self.assertFalse(self.is_active(1))
        self.assertEqual(self.saves, 1)

    def test_space_with_no_alarm_selected_does_nothing(self):
        self.view.clearSelection()
        self.press_space()
        self.assert_untouched()

    # --- Drawing ---

    def test_status_cell_background_matches_its_row(self):
        self.view.clearSelection()
        image = self.view.viewport().grab().toImage()
        scale = image.devicePixelRatio()

        def background(row, column):
            corner = self.cell_rect(row, column).topLeft() + QPoint(3, 3)
            return image.pixelColor(int(corner.x() * scale), int(corner.y() * scale)).name()

        # The table alternates row colours, so the two rows must differ
        self.assertNotEqual(background(0, 0), background(1, 0))
        for row in (0, 1):
            with self.subTest(row=row):
                self.assertEqual(background(row, 2), background(row, 0))

    def test_selected_status_cell_matches_its_row(self):
        self.view.selectRow(1)
        image = self.view.viewport().grab().toImage()
        scale = image.devicePixelRatio()

        def background(column):
            corner = self.cell_rect(1, column).topLeft() + QPoint(3, 3)
            return image.pixelColor(int(corner.x() * scale), int(corner.y() * scale)).name()

        self.assertEqual(background(2), background(0))


if __name__ == "__main__":
    unittest.main()
