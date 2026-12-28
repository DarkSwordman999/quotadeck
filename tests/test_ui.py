"""Offscreen responsive layout: sample data only, no network/credentials."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
from pathlib import Path
import unittest

try:
    from PySide6.QtWidgets import QApplication
    from quotadeck.ui import Window, STYLESHEET, token_amount, progress, RU
    from quotadeck.model import Metric
    from PySide6.QtCore import Qt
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


    def test_two_modes_and_unknown_scale(self):
        app=QApplication.instance() or QApplication([])
        app.setStyleSheet(STYLESHEET)
        with tempfile.TemporaryDirectory() as work:
            w=Window(Path(work),auto_refresh=False,demo=True)
            w.show_widget()
            app.processEvents()
            self.assertTrue(w.compact.isVisible())
            self.assertFalse(w.isVisible())
            self.assertTrue(w.compact.windowFlags()&Qt.FramelessWindowHint)
            self.assertTrue(w.compact.windowFlags()&Qt.Tool)
            self.assertTrue(w.compact.windowFlags()&Qt.WindowStaysOnTopHint)
            w.compact.resize(265,300)
            app.processEvents()
            self.assertEqual(w.compact.width(),265)
            w.show_dashboard()
            app.processEvents()
            self.assertTrue(w.isVisible())
            self.assertTrue(w.compact.isVisible())
            self.assertGreater(w.models_table.rowCount(),0)
            w.close()
            self.assertTrue(w.compact.isVisible())
            self.assertFalse(w.isVisible())
            known=Metric("Context",unit="tokens",used=20,limit=100,remaining=80,kind="context")
            self.assertEqual(token_amount(known,RU),"80 / 100")
            self.assertEqual(token_amount(Metric.percent("quota","account",20),RU),"— / —")
            unknown=progress(Metric("unknown"))
            self.assertFalse(unknown.property("quotaKnown"))
            self.assertEqual(unknown.value(),0)
            self.assertTrue(progress(known).property("quotaKnown"))
            w.compact.hide()
            w.close()
