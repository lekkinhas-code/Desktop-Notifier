"""Check that the stylesheets' images load whichever folder the app is started from."""

import os
import re
import tempfile
import unittest

# Run Qt without showing anything on screen
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QApplication, QTimeEdit

import main
from app_paths import DARK_THEME_FILE, LIGHT_THEME_FILE, UI_IMAGES_DIR

STYLESHEETS = {"dark": DARK_THEME_FILE, "light": LIGHT_THEME_FILE}
URL_PATTERN = re.compile(r'url\(\s*"?([^")]+)"?\s*\)')
COMMENT_PATTERN = re.compile(r"/\*.*?\*/", re.DOTALL)


def image_urls(stylesheet_path):
    """Returns the url(...) values used by the stylesheet's rules, ignoring comments."""
    with open(stylesheet_path, encoding="utf-8") as file:
        return URL_PATTERN.findall(COMMENT_PATTERN.sub("", file.read()))


class StylesheetImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        # Start from a folder unrelated to the project, like a shortcut would
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(temp_dir.name)
        self.addCleanup(self.app.setStyleSheet, "")

    def test_stylesheets_only_use_the_images_prefix(self):
        for theme, path in STYLESHEETS.items():
            urls = image_urls(path)
            with self.subTest(theme=theme):
                self.assertTrue(urls, "expected the arrows to use images")
                for url in urls:
                    self.assertTrue(url.startswith("images:"), url)
                    file_name = url.removeprefix("images:")
                    self.assertTrue(os.path.isfile(os.path.join(UI_IMAGES_DIR, file_name)), url)

    def test_every_stylesheet_image_loads_from_another_folder(self):
        for theme, path in STYLESHEETS.items():
            main.load_stylesheet(self.app, path)
            for url in image_urls(path):
                with self.subTest(theme=theme, url=url):
                    self.assertFalse(QPixmap(url).isNull())

    def test_time_edit_arrows_are_drawn_from_another_folder(self):
        for theme, path in STYLESHEETS.items():
            with self.subTest(theme=theme):
                main.load_stylesheet(self.app, path)
                with_arrows = self.render_time_edit()

                # The same stylesheet, but with every image pointing nowhere
                self.app.setStyleSheet(
                    URL_PATTERN.sub('url("images:missing.svg")', self.app.styleSheet())
                )
                without_arrows = self.render_time_edit()

                self.assertNotEqual(with_arrows, without_arrows)

    def render_time_edit(self):
        time_edit = QTimeEdit()
        time_edit.resize(160, 40)
        image = time_edit.grab().toImage()
        time_edit.deleteLater()
        return image


if __name__ == "__main__":
    unittest.main()
