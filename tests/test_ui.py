"""Offscreen responsive layout: sample data only, no network/credentials."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
from pathlib import Path
import unittest

try:
    from PySide6.QtWidgets import QApplication
    from quotadeck.ui import Window, STYLESHEET
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None, "Qt dependency not installed")
class WidgetTests(unittest.TestCase):
    def test_resizing_and_demo(self):
        app = QApplication.instance() or QApplication([])
        app.setStyleSheet(STYLESHEET)
        with tempfile.TemporaryDirectory() as work:
            window = Window(Path(work), auto_refresh=False, demo=True)
            window.show()
            for width, height in [(320, 270), (480, 520), (850, 620), (1200, 780)]:
                window.resize(width, height)
                app.processEvents()
                window.reflow()
                app.processEvents()
                self.assertEqual(len(window.cards), 3)
                for card in window.cards:
                    self.assertLessEqual(card.width(), window.scroll.viewport().width())
                self.assertFalse(window.refresh.isEnabled())
                self.assertIn("DEMO", window.brand.text())
            window.close()
