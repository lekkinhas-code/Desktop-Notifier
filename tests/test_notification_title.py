"""Check that alarm names fit in a Windows notification title without broken characters."""

import os
import unittest
from types import SimpleNamespace

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QLineEdit

import main

EMOJI = "\U0001F600"  # Two UTF-16 units, like most emoji


def utf16_length(text):
    # Raises if text still contains half an emoji
    return len(text.encode("utf-16-le")) // 2


class FitNotificationTitleTests(unittest.TestCase):
    def test_short_title_is_unchanged(self):
        self.assertEqual(main.fit_notification_title("Morning workout"), "Morning workout")

    def test_title_at_the_limit_is_unchanged(self):
        title = "x" * main.MAX_NOTIFICATION_TITLE_LENGTH
        self.assertEqual(main.fit_notification_title(title), title)

    def test_long_title_is_shortened_with_ellipsis(self):
        fitted = main.fit_notification_title("x" * 100)
        self.assertEqual(fitted, "x" * 62 + "…")
        self.assertEqual(utf16_length(fitted), main.MAX_NOTIFICATION_TITLE_LENGTH)

    def test_space_before_the_cut_is_dropped(self):
        fitted = main.fit_notification_title("a" * 61 + " and more words")
        self.assertEqual(fitted, "a" * 61 + "…")

    def test_emoji_at_the_cut_is_not_split(self):
        fitted = main.fit_notification_title("x" * 61 + EMOJI + " and more")
        self.assertEqual(fitted, "x" * 61 + "…")
        self.assertLessEqual(utf16_length(fitted), main.MAX_NOTIFICATION_TITLE_LENGTH)

    def test_emoji_that_fits_is_kept(self):
        fitted = main.fit_notification_title("x" * 60 + EMOJI + " and more")
        self.assertEqual(fitted, "x" * 60 + EMOJI + "…")
        self.assertEqual(utf16_length(fitted), main.MAX_NOTIFICATION_TITLE_LENGTH)

    def test_half_emoji_in_saved_title_is_removed(self):
        self.assertEqual(main.fit_notification_title("Wake up \ud83d"), "Wake up ")


class TitleFromFormTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.name_field = QLineEdit()
        self.name_field.setMaxLength(main.MAX_NOTIFICATION_TITLE_LENGTH)
        self.window = SimpleNamespace(ui=SimpleNamespace(Name_lineEdit=self.name_field))

    def title_from_form(self):
        return main.MainWindow._title_from_form(self.window)

    def test_field_stops_at_the_notification_limit(self):
        self.name_field.setText("x" * 100)
        self.assertEqual(self.title_from_form(), "x" * main.MAX_NOTIFICATION_TITLE_LENGTH)

    def test_emoji_typed_at_the_limit_leaves_no_half_character(self):
        self.name_field.setText("x" * 62)
        self.name_field.end(False)
        self.name_field.insert(EMOJI)  # Qt keeps only the emoji's first half
        title = self.title_from_form()
        self.assertEqual(title, "x" * 62)
        utf16_length(title)

    def test_empty_name_uses_default_title(self):
        self.name_field.setText("   ")
        self.assertEqual(self.title_from_form(), "Alarm Alert!")


if __name__ == "__main__":
    unittest.main()
