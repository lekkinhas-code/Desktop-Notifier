"""Check that the alarm table and the theme dropdown follow the app's themes.

Windows 11 marks selected rows with a bar in the Windows accent colour (#62,
and in the theme dropdown #70), and scrollbar tracks were drawn as a dotted
pattern (#62). All of it comes from Qt's Windows 11 style, which only draws it
on the Windows platform, so those tests run in a separate Python on it (see
WindowsPlatformTests). They draw into images, so no window is shown. The
scrollbar and dropdown tests use the real stylesheets.
"""

import os
import subprocess
import sys
import unittest
from unittest.mock import MagicMock

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QScrollBar,
    QStyle,
    QStyleFactory,
    QStyleOptionViewItem,
    QTableView,
)

import main
from app_paths import DARK_THEME_FILE, LIGHT_THEME_FILE

ROW = QStyle.PrimitiveElement.PE_PanelItemViewRow
SELECTED = QStyle.StateFlag.State_Selected
# Where a cell sits in its row: the table draws each cell's part of the row
POSITIONS = (
    QStyleOptionViewItem.ViewItemPosition.Beginning,
    QStyleOptionViewItem.ViewItemPosition.Middle,
    QStyleOptionViewItem.ViewItemPosition.End,
)


PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ON_WINDOWS_PLATFORM = os.environ.get("QT_QPA_PLATFORM") == "windows"
ONLY_ON_WINDOWS_PLATFORM = unittest.skipUnless(
    ON_WINDOWS_PLATFORM, "Runs on the Windows platform, from WindowsPlatformTests"
)


@ONLY_ON_WINDOWS_PLATFORM
class SelectionMarkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.windows11 = QStyleFactory.create("windows11")
        self.style = main.NoSelectionMarkerStyle("windows11")
        self.view = QTableView()
        self.addCleanup(self.view.deleteLater)

    def draw_row(self, style, selected, alternate=False, position=POSITIONS[0]):
        """Draws a cell's part of a table row as the view does, and returns the image."""
        image = QImage(240, 36, QImage.Format.Format_ARGB32)
        image.fill(QColor("#1C1F2B"))
        option = QStyleOptionViewItem()
        option.initFrom(self.view)
        option.rect = QRect(0, 0, 240, 36)
        # As the alarm table passes it, in an active window
        option.state |= QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Active
        option.viewItemPosition = position
        option.showDecorationSelected = True
        if selected:
            option.state |= SELECTED
        if alternate:
            option.features |= QStyleOptionViewItem.ViewItemFeature.Alternate
        painter = QPainter(image)
        style.drawPrimitive(ROW, option, painter, self.view)
        painter.end()
        return image

    def test_windows_11_marks_selected_rows(self):
        # Shows the checks below have something to find
        for position in POSITIONS:
            with self.subTest(position=position.name):
                self.assertNotEqual(
                    self.draw_row(self.windows11, selected=True, position=position),
                    self.draw_row(self.windows11, selected=False, position=position),
                )

    def test_a_selected_row_is_drawn_without_the_marker(self):
        for position in POSITIONS:
            with self.subTest(position=position.name):
                self.assertEqual(
                    self.draw_row(self.style, selected=True, position=position),
                    self.draw_row(self.windows11, selected=False, position=position),
                )

    def test_a_selected_alternate_row_keeps_its_colour(self):
        self.assertEqual(
            self.draw_row(self.style, selected=True, alternate=True),
            self.draw_row(self.windows11, selected=False, alternate=True),
        )

    def test_other_rows_look_the_same(self):
        for position in POSITIONS:
            for alternate in (False, True):
                with self.subTest(position=position.name, alternate=alternate):
                    self.assertEqual(
                        self.draw_row(self.style, False, alternate, position),
                        self.draw_row(self.windows11, False, alternate, position),
                    )

    def test_it_is_based_on_the_style_it_was_given(self):
        self.assertEqual(self.style.baseStyle().name(), "windows11")


@unittest.skipUnless(os.name == "nt", "Qt's Windows 11 style only exists on Windows")
@unittest.skipIf(ON_WINDOWS_PLATFORM, "Already on the Windows platform")
class WindowsPlatformTests(unittest.TestCase):
    def test_selection_scrollbar_and_dropdown_tests_pass_there(self):
        result = subprocess.run(
            [
                sys.executable, "-m", "unittest", "-v",
                f"{__name__}.SelectionMarkerTests",
                f"{__name__}.ScrollbarTrackTests",
                f"{__name__}.DropdownItemTests",
            ],
            cwd=PROJECT_DIR,
            env={**os.environ, "QT_QPA_PLATFORM": "windows"},
            capture_output=True,
            text=True,
            timeout=120,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        # They must really have run there, not been skipped
        self.assertNotIn("skipped", result.stderr)


class InstallAppStyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_it_wraps_the_apps_own_style(self):
        # e.g. when the app is started with -style fusion
        app = MagicMock()
        app.style.return_value.name.return_value = "fusion"

        main.install_app_style(app)

        style = app.setStyle.call_args.args[0]
        self.assertIsInstance(style, main.NoSelectionMarkerStyle)
        self.assertEqual(style.baseStyle().name(), "fusion")


@ONLY_ON_WINDOWS_PLATFORM
class ScrollbarTrackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(self.app.setStyleSheet, "")

    def track_colours(self, theme_file, orientation):
        """Colours in the empty track of a scrollbar whose handle is at the start."""
        main.load_stylesheet(self.app, theme_file)
        scrollbar = QScrollBar(orientation)
        self.addCleanup(scrollbar.deleteLater)
        scrollbar.setRange(0, 1000)
        scrollbar.setPageStep(50)
        if orientation == Qt.Orientation.Vertical:
            scrollbar.setFixedSize(10, 300)
        else:
            scrollbar.setFixedSize(300, 10)

        image = scrollbar.grab().toImage()
        ratio = image.devicePixelRatio()
        # Well past the handle (it starts at the top or left), away from the edges
        if orientation == Qt.Orientation.Vertical:
            points = [(x, y) for x in range(4, 6) for y in range(150, 290)]
        else:
            points = [(x, y) for x in range(150, 290) for y in range(4, 6)]
        return {image.pixelColor(int(x * ratio), int(y * ratio)).name() for x, y in points}

    def test_tracks_are_a_plain_colour(self):
        for theme_file in (DARK_THEME_FILE, LIGHT_THEME_FILE):
            for orientation in (Qt.Orientation.Vertical, Qt.Orientation.Horizontal):
                with self.subTest(theme=os.path.basename(theme_file), orientation=orientation.name):
                    colours = self.track_colours(theme_file, orientation)
                    self.assertEqual(len(colours), 1, f"Track drawn with {sorted(colours)}")



# Each theme's dropdown list: its background, and its selection colours
DROPDOWN_THEMES = {
    "dark": (DARK_THEME_FILE, QColor("#1C1F2B"), QColor(245, 166, 35), 0.18, QColor("#F5A623")),
    "light": (LIGHT_THEME_FILE, QColor("#FFFFFF"), QColor(245, 166, 35), 0.15, QColor("#C47D0E")),
}


def blend(colour, alpha, background):
    """The colour a translucent colour gives drawn over a background."""
    return QColor(*(
        round(alpha * part + (1 - alpha) * base)
        for part, base in zip(colour.getRgb()[:3], background.getRgb()[:3])
    ))


def close(first, second, tolerance):
    return all(abs(a - b) <= tolerance for a, b in zip(first.getRgb()[:3], second.getRgb()[:3]))


@ONLY_ON_WINDOWS_PLATFORM
class DropdownItemTests(unittest.TestCase):
    """The theme dropdown's items, drawn as its list draws them (#70)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(self.app.setStyleSheet, "")

    def draw_item(self, theme, state):
        """Draws the dropdown's "Dark Mode" item in a theme, and returns the image."""
        theme_file, background = DROPDOWN_THEMES[theme][:2]
        main.load_stylesheet(self.app, theme_file)
        combo = QComboBox()
        self.addCleanup(combo.deleteLater)
        combo.addItems(["System Default", "Dark Mode", "Light Mode"])
        view = combo.view()

        image = QImage(300, 32, QImage.Format.Format_ARGB32)
        image.fill(background)
        option = QStyleOptionViewItem()
        view.initViewItemOption(option)
        option.rect = QRect(0, 0, 300, 32)
        option.state = QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Active | state
        painter = QPainter(image)
        view.itemDelegate().paint(painter, option, view.model().index(1, 0))
        painter.end()
        return image

    def test_the_current_item_has_no_accent_bar(self):
        for theme in DROPDOWN_THEMES:
            with self.subTest(theme=theme):
                image = self.draw_item(theme, SELECTED)
                past_the_text = image.pixelColor(290, 16)

                left_edge = {image.pixelColor(x, 16).name() for x in range(6)}

                self.assertEqual(left_edge, {past_the_text.name()})

    def test_the_current_item_uses_the_themes_selection_colours(self):
        for theme, (_, background, amber, alpha, text_colour) in DROPDOWN_THEMES.items():
            with self.subTest(theme=theme):
                image = self.draw_item(theme, SELECTED)

                self.assertTrue(close(image.pixelColor(290, 16), blend(amber, alpha, background), 2))
                text = [image.pixelColor(x, y) for x in range(6, 120) for y in range(8, 24)]
                self.assertTrue(any(close(pixel, text_colour, 24) for pixel in text))

    def test_hovering_an_item_adds_no_windows_highlight(self):
        # While the list is open the current item follows the mouse, so it
        # shows which item the mouse is on
        for theme in DROPDOWN_THEMES:
            with self.subTest(theme=theme):
                self.assertEqual(
                    self.draw_item(theme, QStyle.StateFlag.State_MouseOver),
                    self.draw_item(theme, QStyle.StateFlag.State_None),
                )


if __name__ == "__main__":
    unittest.main()
