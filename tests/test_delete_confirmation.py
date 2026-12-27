"""Check that deleting an alarm asks first, from the button or the Delete key.

Builds the real main window off-screen. The alarm and settings files and the
scheduler are replaced, so nothing on disk changes. The confirmation dialog
never opens for real: its exec() is replaced by one that records the dialog
(including the colours the theme gave it) and clicks the button the test picks.
"""

import os
import tempfile
import unittest
from unittest.mock import patch

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent, QPalette
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox

import main
from tests.qt_helpers import delete_now
from alarm_model import Alarm

DELETE = "Delete"
CANCEL = "Cancel"
CLOSE = None  # Dialog closed without clicking a button

# What each theme's stylesheet gives the dialog: the card background, primary
# and secondary text, a red Delete button and a neutral Cancel button
THEME_COLOURS = {
    "dark": {
        "background": "#1c1f2b",
        "question": "#edeff5",
        "note": "#8a90a3",
        "delete": "#e5484d",
        "cancel": ("#edeff5", "#262a3a"),
    },
    "light": {
        "background": "#ffffff",
        "question": "#1c1f2b",
        "note": "#6b7080",
        "delete": "#e5484d",
        "cancel": ("#1c1f2b", "#f3efe8"),
    },
}


def dialog_colours(box):
    """Returns the colours the stylesheet gave the confirmation dialog."""
    box.show()  # Widgets get their stylesheet when they're first shown
    question = box.findChild(QLabel, "qt_msgbox_label")
    note = box.findChild(QLabel, "qt_msgbox_informativelabel")
    delete = next(b for b in box.buttons() if b.text() == DELETE)
    cancel = next(b for b in box.buttons() if b.text() == CANCEL)
    colours = {
        "background": box.palette().color(QPalette.ColorRole.Window).name(),
        "question": question.palette().color(QPalette.ColorRole.WindowText).name(),
        "note": note.palette().color(QPalette.ColorRole.WindowText).name(),
        "delete": delete.palette().color(QPalette.ColorRole.ButtonText).name(),
        "cancel": (
            cancel.palette().color(QPalette.ColorRole.ButtonText).name(),
            cancel.palette().color(QPalette.ColorRole.Button).name(),
        ),
    }
    box.hide()
    return colours


class DeleteConfirmationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.wake_up = Alarm("07:30", "Wake up")
        self.gym = Alarm("18:00", "Gym")
        self.saves = 0
        self.dialogs = []
        self.answer = DELETE

        def count_save(window):
            self.saves += 1

        def load_two_alarms(window):
            window.alarms = [self.wake_up, self.gym]
            window.update_table_display()

        test = self

        def answer_dialog(box):
            test.dialogs.append(
                {
                    "title": box.windowTitle(),
                    "text": box.text(),
                    "format": box.textFormat(),
                    "default": box.defaultButton().text(),
                    "escape": box.escapeButton().text(),
                    "buttons": sorted(button.text() for button in box.buttons()),
                    "icon": box.icon(),
                    # Read after dialog_colours() has shown it and given it its style
                    "colours": dialog_colours(box),
                    "question_font": box.findChild(QLabel, "qt_msgbox_label").font(),
                }
            )
            if test.answer is not CLOSE:
                next(b for b in box.buttons() if b.text() == test.answer).click()
            return 0

        for patcher in (
            patch.object(main, "SETTINGS_FILE", os.path.join(temp_dir.name, "settings.ini")),
            patch.object(main.MainWindow, "save_alarms", count_save),
            patch.object(main.MainWindow, "_start_scheduler", lambda window: None),
            patch.object(main.MainWindow, "load_alarms", load_two_alarms),
            patch.object(QMessageBox, "exec", answer_dialog),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

        self.window = main.MainWindow()
        self.addCleanup(delete_now, self.window)
        self.addCleanup(self.app.setStyleSheet, "")
        self.window.show()
        QTest.qWaitForWindowExposed(self.window)
        self.table = self.window.ui.Alert_tableView

    def press_delete(self, auto_repeat=False):
        event = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier, "", auto_repeat
        )
        QApplication.sendEvent(self.table, event)

    def titles(self):
        return [alarm.title for alarm in self.window.alarms]

    # --- The Delete button ---

    def test_confirming_deletes_the_selected_alarm(self):
        self.table.selectRow(1)
        self.window.ui.Delete_pushButton.click()

        self.assertEqual(len(self.dialogs), 1)
        self.assertEqual(self.titles(), ["Wake up"])
        self.assertEqual(self.saves, 1)
        self.assertEqual(self.window.table_model.rowCount(), 1)

    def test_cancelling_keeps_the_alarm(self):
        self.answer = CANCEL
        self.table.selectRow(1)
        self.window.ui.Delete_pushButton.click()

        self.assertEqual(len(self.dialogs), 1)
        self.assertEqual(self.titles(), ["Wake up", "Gym"])
        self.assertEqual(self.saves, 0)
        self.assertEqual(self.window.table_model.rowCount(), 2)

    def test_closing_the_dialog_keeps_the_alarm(self):
        self.answer = CLOSE
        self.table.selectRow(0)
        self.window.delete_alarm()

        self.assertEqual(self.titles(), ["Wake up", "Gym"])
        self.assertEqual(self.saves, 0)

    def test_nothing_selected_asks_nothing(self):
        self.table.clearSelection()
        self.window.ui.Delete_pushButton.click()

        self.assertEqual(self.dialogs, [])
        self.assertEqual(self.titles(), ["Wake up", "Gym"])

    def test_question_names_the_alarm_and_defaults_to_cancel(self):
        self.answer = CANCEL
        self.table.selectRow(0)
        self.window.delete_alarm()

        dialog = self.dialogs[0]
        self.assertEqual(dialog["title"], "Delete alarm?")
        self.assertEqual(dialog["text"], "Delete 'Wake up' (07:30)?")
        self.assertEqual(dialog["buttons"], [CANCEL, DELETE])
        # Enter or Esc after a mis-click must not delete anything
        self.assertEqual(dialog["default"], CANCEL)
        self.assertEqual(dialog["escape"], CANCEL)

    def test_dialog_follows_the_theme(self):
        self.answer = CANCEL
        self.table.selectRow(0)
        for theme in ("dark", "light"):
            with self.subTest(theme=theme):
                combo = self.window.ui.Theme_comboBox
                combo.setCurrentIndex(combo.findData(theme))
                self.dialogs.clear()

                self.window.delete_alarm()

                dialog = self.dialogs[0]
                self.assertEqual(dialog["colours"], THEME_COLOURS[theme])
                # The question stands out; Windows' blue question icon is left out
                self.assertEqual(dialog["question_font"].pixelSize(), 15)
                self.assertEqual(dialog["question_font"].weight(), 600)
                self.assertEqual(dialog["icon"], QMessageBox.Icon.NoIcon)

    def test_alarm_name_is_shown_as_plain_text(self):
        # A name that looks like HTML must be shown as typed, not rendered
        self.wake_up.title = "<b>Pay</b> rent"
        self.window.update_table_display()
        self.answer = CANCEL
        self.table.selectRow(0)
        self.window.delete_alarm()

        self.assertEqual(self.dialogs[0]["format"], Qt.TextFormat.PlainText)
        self.assertEqual(self.dialogs[0]["text"], "Delete '<b>Pay</b> rent' (07:30)?")

    # --- The Delete key ---

    def test_delete_key_asks_and_deletes(self):
        self.table.setFocus()
        self.table.selectRow(0)
        QTest.keyClick(self.table, Qt.Key.Key_Delete)

        self.assertEqual(len(self.dialogs), 1)
        self.assertEqual(self.titles(), ["Gym"])

    def test_delete_key_respects_cancel(self):
        self.answer = CANCEL
        self.table.setFocus()
        self.table.selectRow(0)
        QTest.keyClick(self.table, Qt.Key.Key_Delete)

        self.assertEqual(len(self.dialogs), 1)
        self.assertEqual(self.titles(), ["Wake up", "Gym"])

    def test_delete_key_with_nothing_selected_asks_nothing(self):
        self.table.setFocus()
        self.table.clearSelection()
        QTest.keyClick(self.table, Qt.Key.Key_Delete)

        self.assertEqual(self.dialogs, [])
        self.assertEqual(self.titles(), ["Wake up", "Gym"])

    def test_held_delete_key_asks_only_once(self):
        self.table.setFocus()
        self.table.selectRow(0)
        self.press_delete()
        # Key repeats from holding it down must not delete the next alarm too
        self.press_delete(auto_repeat=True)

        self.assertEqual(len(self.dialogs), 1)
        self.assertEqual(self.titles(), ["Gym"])

    def test_delete_key_in_the_name_field_only_edits_text(self):
        name_field = self.window.ui.Name_lineEdit
        name_field.setText("Read")
        name_field.setFocus()
        name_field.setCursorPosition(0)
        self.table.selectRow(0)
        QTest.keyClick(name_field, Qt.Key.Key_Delete)

        self.assertEqual(self.dialogs, [])
        self.assertEqual(name_field.text(), "ead")
        self.assertEqual(self.titles(), ["Wake up", "Gym"])


if __name__ == "__main__":
    unittest.main()
