"""Offscreen responsive layout: sample data only, no network/credentials."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
from pathlib import Path
import unittest

try:
    from PySide6.QtWidgets import QApplication
    from quotadeck.ui import Window, STYLESHEET, token_amount, progress, RU, FCCPicker, ModelDialog, model_quota, quota_summary_text, source_unknown_reason
    from quotadeck.model import Metric, ModelRow, Snapshot
    from PySide6.QtCore import Qt
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None, "Qt dependency not installed")
class WidgetTests(unittest.TestCase):
    def test_visible_manual_quota_button_without_background_probe(self):
        from PySide6.QtWidgets import QPushButton
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as work:
            w=Window(Path(work),auto_refresh=False,demo=True)
            app.processEvents()
            try:
                buttons=[b for b in w.compact.findChildren(QPushButton) if b.text()=="Проверить лимиты"]
                self.assertTrue(buttons)
                self.assertEqual(buttons[0].objectName(),"primary")
                self.assertFalse(hasattr(w,"probe_timer"))
            finally:
                w.close()

    def test_explicit_quota_status_and_remaining_columns(self):
        from quotadeck.ui import model_status, quantity_text
        import time
        row=ModelRow("Groq","openai/gpt-oss-20b",provider_id="groq")
        unsupported=ModelRow("Agnes","agnes",provider_id="agnes")
        snap=Snapshot("fcc","ok","fixture",models=(row,unsupported))
        self.assertEqual(model_status(snap,row,RU),"Готов к проверке")
        self.assertEqual(model_status(snap,unsupported,RU),"Провайдер не сообщает")
        m=Metric("RPD","groq/openai/gpt-oss-20b","requests",1,100,99,kind="quota",valid_until=time.time()-1,observed_at=time.time()-61)
        aged=Snapshot("fcc","ok","fixture",models=(row,),metrics=(m,))
        self.assertEqual(model_status(aged,row,RU),"Замер устарел")
        self.assertIn("было 99 / 100",quantity_text(m,RU))

    def test_observation_refreshes_open_model_table(self):
        import time
        from quotadeck.telemetry import save_observation
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            w=Window(root,auto_refresh=False)
            try:
                row=ModelRow("Groq","observed-test",provider_id="groq")
                snap=Snapshot("fcc","ok","fixture",models=(row,))
                w._observed("fcc",snap)
                dlg=ModelDialog(w,w.snapshots["fcc"],RU,w)
                self.assertEqual(dlg.table.item(0,4).text(),"—")
                save_observation(root,"groq",row.model,{"x-ratelimit-limit-tokens":"100","x-ratelimit-remaining-tokens":"75"},time.time())
                w.sync_observer()
                app.processEvents()
                self.assertIn("75",dlg.table.item(0,4).text())
                self.assertIn("75 / 100",dlg.table.item(0,5).text())
                dlg.close()
            finally:
                w.close()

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


    def test_fcc_catalog_selection_and_unknown_quota(self):
        app=QApplication.instance() or QApplication([])
        app.setStyleSheet(STYLESHEET)
        with tempfile.TemporaryDirectory() as work:
            w=Window(Path(work),auto_refresh=False,demo=True)
            snap=Snapshot("fcc","ok","test",models=(
                ModelRow("Provider A","model-1","active",provider_id="a"),
                ModelRow("Provider A","model-2","catalog",provider_id="a"),
                ModelRow("Provider B","model-3","catalog",provider_id="b"),
            ),metrics=(
                Metric.percent("Shared", "account", 20),
                Metric("Reported",scope="a/model-2",unit="tokens",used=20,
                       limit=100,remaining=80,kind="quota"),
            ),active_model="a/model-1")
            w.snapshots["fcc"]=snap
            w.redraw()
            picker=next(card.fcc_picker for card in w.cards if hasattr(card,"fcc_picker"))
            self.assertEqual(picker.provider.count(),3)
            self.assertEqual(picker.selected_row().model,"model-1")
            self.assertEqual(model_quota(snap,picker.selected_row()),[])
            picker.provider_selected(picker.provider.findData("a"))
            picker.model_selected(picker.model.findData("model-2"))
            self.assertEqual(picker.selected_row().model,"model-2")
            self.assertEqual(model_quota(snap,picker.selected_row())[0].remaining,80)
            compact=w.compact.findChildren(FCCPicker)[-1]
            self.assertEqual(compact.selected_row().model,"model-2")
            self.assertEqual(snap.active_model,"a/model-1")
            dialog=ModelDialog(w,snap,RU,w)
            self.assertEqual(dialog.table.rowCount(),3)
            dialog.availability.setCurrentIndex(dialog.availability.findData("remaining"))
            self.assertEqual(sum(not dialog.table.isRowHidden(i) for i in range(3)),1)
            dialog.availability.setCurrentIndex(0)
            dialog.provider.setCurrentIndex(dialog.provider.findData("b"))
            self.assertEqual(sum(not dialog.table.isRowHidden(i) for i in range(3)),1)
            dialog.table.selectRow(2)
            dialog.choose()
            self.assertEqual(w.settings.fcc_display_model,"model-3")
            self.assertEqual(picker.selected_row().model,"model-3")
            self.assertEqual(model_quota(snap,picker.selected_row()),[])
            w.redraw()
            picker=next(card.fcc_picker for card in w.cards if hasattr(card,"fcc_picker"))
            self.assertEqual(picker.selected_row().model,"model-3")
            picker.provider_selected(0)
            self.assertEqual(w.settings.fcc_display_provider,"")
            self.assertEqual(picker.selected_row().model,"model-1")
            w.close()


    def test_prominent_availability_button_and_live_table(self):
        app=QApplication.instance() or QApplication([])
        app.setStyleSheet(STYLESHEET)
        with tempfile.TemporaryDirectory() as work:
            w=Window(Path(work),auto_refresh=False,demo=True)
            w.show_widget()
            app.processEvents()
            self.assertIn("Детали",w.compact.availability_button.text())
            self.assertIn("Остаток",w.compact.availability_button.text())
            self.assertTrue(w.compact.availability_button.isVisible())
            w.compact.availability_button.click()
            app.processEvents()
            d=w.availability_dialog
            self.assertTrue(d.isVisible())
            self.assertGreater(d.row_counts["remaining"],0)
            self.assertGreater(d.row_counts["exhausted"],0)
            self.assertGreater(d.row_counts["unknown"],0)
            remaining=d.tables["remaining"][0]
            self.assertTrue(any("%" in remaining.item(i,2).text() for i in range(remaining.rowCount())))
            w.snapshots={"codex":Snapshot("codex","ok","fixture",metrics=(
                Metric.percent("5h","account",100),Metric.percent("7d","account",100)))}
            w.redraw()
            self.assertEqual(d.row_counts["remaining"],0)
            self.assertIn("исчерпаны",d.summary.text())
            w.show_availability()
            self.assertEqual(d.tabs.currentIndex(),1)
            d.hide();w.compact.hide();w.close()


    def test_summary_is_informative_and_uncatalogued_provider_visible(self):
        app=QApplication.instance() or QApplication([])
        app.setStyleSheet(STYLESHEET)
        with tempfile.TemporaryDirectory() as work:
            w=Window(Path(work),auto_refresh=False,demo=True)
            w.snapshots={"codex":Snapshot("codex","ok","fixture",metrics=(
                Metric.percent("5h","account",39),Metric.percent("7d","account",42))),
                "fcc":Snapshot("fcc","ok","fixture",models=(
                    ModelRow("A","model-a","catalog",provider_id="a"),
                    ModelRow("B","Catalog unavailable","configured",provider_id="b"),
                ))}
            w.redraw()
            self.assertIn("61%",quota_summary_text(w,True))
            self.assertIn("58%",quota_summary_text(w,True))
            self.assertIn("Детали",w.compact.availability_button.text())
            picker=next(card.fcc_picker for card in w.cards if hasattr(card,"fcc_picker"))
            self.assertGreaterEqual(picker.provider.findData("b"),0)
            picker.provider_selected(picker.provider.findData("b"))
            self.assertIn("Каталог",picker.detail.text())
            self.assertFalse(picker.model.isEnabled())
            dialog=ModelDialog(w,w.snapshots["fcc"],RU,w)
            self.assertEqual(dialog.table.rowCount(),2)
            self.assertEqual(dialog.table.item(1,1).text(),"Каталог не получен")
            self.assertIn("не публикует",source_unknown_reason("fcc",w.snapshots["fcc"],RU))
            w.close()
