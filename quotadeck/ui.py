"""Responsive Qt desktop widget. The adapters run off the UI thread."""

from __future__ import annotations

from datetime import datetime
import logging
import sys

from PySide6.QtCore import Qt, QObject, Signal, Slot, QRunnable, QThreadPool, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QScrollArea,
    QFrame,
    QProgressBar,
    QDialog,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QCheckBox,
    QSpinBox,
    QFormLayout,
    QMessageBox,
    QComboBox,
    QSizePolicy,
    QSystemTrayIcon,
    QMenu,
)

from .model import Metric, unavailable
from .storage import Settings, Cache, Vault, data_dir
from .service import collect_all
from .claude_hook import install_hook, uninstall_hook

STYLESHEET = """
QMainWindow,QDialog,QWidget#base {background:#0d1218;color:#edf2f7;}
QWidget {font-family:'Segoe UI', sans-serif;font-size:12px;color:#edf2f7;}
QLabel#brand {font-size:26px;font-weight:700;letter-spacing:1px;color:#edf2f7;}
QLabel#subtitle,QLabel#muted {color:#97a9ba;font-size:11px;}
QLabel#cardTitle {font-size:17px;font-weight:600;}
QLabel#value {font-size:19px;font-weight:700;color:#e8f4f2;}
QLabel#pill {font-size:10px;font-weight:700;padding:3px 8px;border-radius:8px;}
QFrame#card {background:#151e28;border:1px solid #293847;border-radius:12px;}
QFrame#divider {background:#283744;border:0;max-height:1px;}
QPushButton,QToolButton {background:#223341;border:1px solid #345365;color:#dbe8f0;
    border-radius:8px;padding:7px 12px;font-weight:600;}
QPushButton:hover,QToolButton:hover {background:#314b5d;border-color:#65c8cd;}
QPushButton:pressed {background:#172a38;}
QPushButton:disabled {background:#1b2630;color:#526373;border-color:#27343e;}
QPushButton#primary {background:#1b776e;color:#effffc;border-color:#318c81;}
QProgressBar {background:#273641;border:none;border-radius:4px;max-height:8px;}
QProgressBar::chunk {background:#40d7b4;border-radius:4px;}
QScrollArea {border:0;background:#0d1218;}
QScrollArea>QWidget>QWidget {background:#0d1218;}
QScrollBar:vertical {background:#192530;width:9px;border-radius:4px;margin:2px;}
QScrollBar::handle:vertical {background:#3a5366;border-radius:4px;min-height:28px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QLineEdit,QSpinBox,QComboBox {background:#101a23;border:1px solid #354b5c;border-radius:7px;padding:7px;color:#e1e9ee;}
QTableWidget {background:#151e28;alternate-background-color:#1b2935;gridline-color:#283744;border:none;}
QHeaderView::section {background:#243441;color:#dce7ef;padding:8px;border:0;}
QCheckBox {spacing:7px;}
QMenu {background:#151e28;color:#edf2f7;}
"""

RU = {
    "refresh": "Обновить",
    "settings": "Настройки",
    "subtitle": "Лимиты ИИ • локальный мониторинг",
    "always": "Поверх окон",
    "wait": "Получение данных…",
    "ready": "Обновлено",
    "unknown": "Нет данных",
    "unlimited": "Без лимита ключа",
    "stale": "КЕШ",
    "models": "МОДЕЛИ",
    "online": "АКТУАЛЬНО",
    "offline": "НЕДОСТУПНО",
    "unknown_limit": "Остаток не опубликован",
    "scope": "Область",
    "search": "Поиск по моделям или провайдерам",
    "close": "Закрыть",
    "apply": "Сохранить",
    "key": "Ключ API (не экспортируется)",
    "connect": "Связать Claude Code",
    "remove_hook": "Отключить Claude hook",
    "interval": "Обновлять (сек.)",
    "port": "Порт FCC (127.0.0.1)",
    "language": "Язык",
    "provider": "Источник / название",
    "empty": "Включите источники в настройках",
    "stale_note": "Кеш: данные не обновились",
    "live_note": "Получено",
    "expired": "Окно истекло; обновление необходимо",
}
EN = {
    "refresh": "Refresh",
    "settings": "Settings",
    "subtitle": "AI limits • local monitoring",
    "always": "Always on top",
    "wait": "Fetching data…",
    "ready": "Updated",
    "unknown": "Unknown",
    "unlimited": "Uncapped key",
    "stale": "CACHE",
    "models": "MODELS",
    "online": "DATA",
    "offline": "UNAVAILABLE",
    "unknown_limit": "Remaining quota not exposed",
    "scope": "Scope",
    "search": "Search models or providers",
    "close": "Close",
    "apply": "Save",
    "key": "API key (never exported)",
    "connect": "Connect Claude Code",
    "remove_hook": "Remove Claude hook",
    "interval": "Refresh interval (s)",
    "port": "FCC port (127.0.0.1)",
    "language": "Language",
    "provider": "Source / display name",
    "empty": "Enable a source in Settings",
    "stale_note": "Cache: source did not refresh",
    "live_note": "Observed",
    "expired": "Window expired; refresh required",
}


def human(value, unit):
    if value is None:
        return "—"
    if unit == "%":
        return f"{value:.0f}%" if float(value).is_integer() else f"{value:.1f}%"
    if unit.lower() == "usd":
        return f"${value:,.2f}"
    return f"{value:,.0f}"


def clock_text(value):
    return (
        datetime.fromtimestamp(value).strftime("%d.%m %H:%M")
        if value is not None and value > 0
        else "—"
    )


def muted(text):
    item = QLabel(text)
    item.setObjectName("muted")
    item.setWordWrap(True)
    return item


class ModelDialog(QDialog):
    def __init__(self, parent, snapshot, text):
        super().__init__(parent)
        self.setWindowTitle("QuotaDeck — " + snapshot.provider)
        self.resize(690, 460)
        layout = QVBoxLayout(self)
        heading = QLabel(f"{text['models']} · {len(snapshot.models)}")
        heading.setObjectName("cardTitle")
        layout.addWidget(heading)
        layout.addWidget(muted(snapshot.note))
        search = QLineEdit()
        search.setPlaceholderText(text["search"])
        layout.addWidget(search)
        table = QTableWidget(len(snapshot.models), 4)
        table.setHorizontalHeaderLabels(["Provider", "Model", "Status", "Quota"])
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for i, row in enumerate(snapshot.models):
            for j, value in enumerate((row.provider, row.model, row.status, row.note)):
                table.setItem(i, j, QTableWidgetItem(value))
        layout.addWidget(table)
        search.textChanged.connect(
            lambda value: [
                table.setRowHidden(
                    i,
                    value.casefold()
                    not in " ".join((r.provider, r.model, r.status, r.note)).casefold(),
                )
                for i, r in enumerate(snapshot.models)
            ]
        )
        close = QPushButton(text["close"])
        close.clicked.connect(self.accept)
        layout.addWidget(close)


def metric_widget(metric: Metric, text, stale=False):
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(3)
    top = QHBoxLayout()
    translated = {
        "5h window": "5 ч · остаток",
        "7d window": "7 д · остаток",
        "Context window": "Контекст сессии",
        "Gateway spend": "Лимит расходов",
    }
    ru = text is RU
    title = QLabel(translated.get(metric.title, metric.title) if ru else metric.title)
    title.setWordWrap(True)
    top.addWidget(title, 1)
    expired = metric.expired()
    if expired:
        display = text["unknown"]
    elif metric.kind in ("quota", "context") and metric.remaining is not None:
        display = human(metric.remaining, metric.unit)
        if metric.unit != "%":
            display += " left"
    elif metric.kind == "usage":
        display = human(metric.used, metric.unit) + " " + metric.unit
    elif metric.kind == "unlimited":
        display = text["unlimited"]
    elif metric.kind == "catalog":
        display = (
            f"Моделей: {int(metric.used or 0)}"
            if text is RU
            else f"{int(metric.used or 0)} models"
        )
    else:
        display = text["unknown"]
    val = QLabel(display)
    val.setObjectName("value")
    val.setWordWrap(True)
    val.setAlignment(Qt.AlignmentFlag.AlignRight)
    top.addWidget(val, 1)
    layout.addLayout(top)
    percent = metric.remaining_percent
    if percent is not None and not expired:
        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setValue(round(percent * 10))
        bar.setTextVisible(False)
        color = (
            "#f65a66" if percent <= 10 else "#f2b660" if percent <= 30 else "#40d7b4"
        )
        if stale:
            color = "#74899a"
        bar.setStyleSheet(
            "QProgressBar::chunk {background:" + color + ";border-radius:4px;}"
        )
        layout.addWidget(bar)
    bits = [metric.scope]
    if metric.kind == "catalog":
        bits.append(text["unknown_limit"])
    elif metric.kind == "usage":
        bits.append("Потреблено" if ru else "Observed usage")
    elif metric.kind == "context":
        bits.append("Не лимит подписки" if ru else "Not subscription quota")
    elif metric.reset_at:
        bits.append(("Сброс " if ru else "Reset ") + clock_text(metric.reset_at))
    if expired:
        bits.append(text["expired"])
    if (
        metric.note
        and metric.kind not in ("catalog", "context")
        and not (ru and metric.unit == "%")
    ):
        bits.append(metric.note)
    layout.addWidget(muted(" · ".join(bits)))
    return box


class Card(QFrame):
    def __init__(self, parent, key, snapshot, name, text):
        super().__init__(parent)
        self.setObjectName("card")
        self.setMinimumWidth(230)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(9)
        head = QHBoxLayout()
        title = QLabel(name)
        title.setObjectName("cardTitle")
        title.setWordWrap(True)
        head.addWidget(title, 1)
        status = QLabel(
            text["stale"]
            if snapshot.stale
            else text["online"]
            if snapshot.status == "ok"
            else text["offline"]
        )
        status.setObjectName("pill")
        colors = (
            ("#354653", "#b3c4d2")
            if snapshot.stale
            else ("#173a36", "#60e7c3")
            if snapshot.status == "ok"
            else ("#462b31", "#ff9c9e")
        )
        status.setStyleSheet(
            f"QLabel#pill{{background:{colors[0]};color:{colors[1]};}}"
        )
        head.addWidget(status)
        layout.addLayout(head)
        layout.addWidget(muted(snapshot.note))
        for metric in snapshot.metrics[:8]:
            divider = QFrame()
            divider.setObjectName("divider")
            divider.setFrameShape(QFrame.Shape.NoFrame)
            divider.setFixedHeight(1)
            layout.addWidget(divider)
            layout.addWidget(metric_widget(metric, text, snapshot.stale))
        if len(snapshot.metrics) > 8:
            layout.addWidget(muted(f"+ {len(snapshot.metrics) - 8} more"))
        if not snapshot.metrics:
            layout.addWidget(muted(text["unknown_limit"]))
        footer = QHBoxLayout()
        footer.addWidget(
            muted(f"{text['live_note']}: {clock_text(snapshot.observed_at)}"), 1
        )
        if snapshot.models:
            button = QPushButton(f"{text['models']} · {len(snapshot.models)}")
            button.clicked.connect(lambda: ModelDialog(self, snapshot, text).exec())
            footer.addWidget(button)
        layout.addLayout(footer)


class SettingsDialog(QDialog):
    def __init__(self, parent, settings, root, text):
        super().__init__(parent)
        self.settings = settings
        self.root = root
        self.text = text
        self.setWindowTitle("QuotaDeck · " + text["settings"])
        self.resize(570, 560)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.interval = QSpinBox()
        self.interval.setRange(60, 1800)
        self.interval.setValue(settings.refresh_seconds)
        form.addRow(text["interval"], self.interval)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(settings.fcc_port)
        form.addRow(text["port"], self.port)
        self.lang = QComboBox()
        self.lang.addItems(["ru", "en"])
        self.lang.setCurrentText(settings.language)
        form.addRow(text["language"], self.lang)
        self.pin = QCheckBox(text["always"])
        self.pin.setChecked(settings.always_on_top)
        form.addRow(self.pin)
        layout.addWidget(muted(text["provider"]))
        self.checkboxes = {}
        self.names = {}
        self.keys = {}
        self.remove = {}
        for name, value in settings.enabled.items():
            row = QHBoxLayout()
            enabled = QCheckBox(name)
            enabled.setChecked(value)
            row.addWidget(enabled)
            label = QLineEdit(settings.names[name])
            label.setMaxLength(80)
            row.addWidget(label, 1)
            layout.addLayout(row)
            self.checkboxes[name] = enabled
            self.names[name] = label
            if name in ("openrouter", "anthropic-admin"):
                key = QLineEdit()
                key.setEchoMode(QLineEdit.EchoMode.Password)
                key.setPlaceholderText(text["key"])
                key.setMaxLength(8192)
                delete = QCheckBox("Remove saved key")
                row2 = QHBoxLayout()
                row2.addWidget(key, 1)
                row2.addWidget(delete)
                layout.addLayout(row2)
                self.keys[name] = key
                self.remove[name] = delete
        actions = QHBoxLayout()
        connect = QPushButton(text["connect"])
        connect.clicked.connect(self._install)
        actions.addWidget(connect)
        remove = QPushButton(text["remove_hook"])
        remove.clicked.connect(self._remove)
        actions.addWidget(remove)
        layout.addLayout(actions)
        layout.addWidget(
            muted(
                "Claude uses the official statusline. No inference probe. Existing custom statusline is never overwritten."
            )
        )
        save = QPushButton(text["apply"])
        save.setObjectName("primary")
        save.clicked.connect(self._save)
        layout.addWidget(save)

    def _install(self):
        try:
            QMessageBox.information(self, "Claude Code", install_hook(root=self.root))
        except (OSError, ValueError, RuntimeError) as err:
            QMessageBox.warning(self, "Claude Code", str(err)[:160])

    def _remove(self):
        try:
            QMessageBox.information(self, "Claude Code", uninstall_hook(root=self.root))
        except (OSError, ValueError, RuntimeError):
            QMessageBox.warning(
                self,
                "Claude Code",
                "No matching installed statusline. Existing settings preserved.",
            )

    def _save(self):
        vault = Vault()
        try:
            for name, key in self.keys.items():
                if self.remove[name].isChecked():
                    vault.delete(name)
                elif key.text():
                    vault.set(name, key.text())
            for key in self.keys.values():
                key.clear()
        except (RuntimeError, ValueError, OSError, ImportError):
            QMessageBox.warning(
                self,
                "Credential Manager",
                "Credentials could not be stored securely; no plaintext fallback.",
            )
            return
        self.settings.refresh_seconds = self.interval.value()
        self.settings.fcc_port = self.port.value()
        self.settings.language = self.lang.currentText()
        self.settings.always_on_top = self.pin.isChecked()
        for name in self.checkboxes:
            self.settings.enabled[name] = self.checkboxes[name].isChecked()
            self.settings.names[name] = self.names[name].text().strip() or name
        self.settings.save(self.root)
        self.accept()


class WorkerSignals(QObject):
    observed = Signal(str, object)
    finished = Signal(object)


class Worker(QRunnable):
    def __init__(self, settings, root):
        super().__init__()
        self.settings = settings
        self.root = root
        self.signals = WorkerSignals()

    @Slot()
    def run(self):
        try:
            r = collect_all(
                self.settings,
                self.root,
                on_result=lambda k, v: self.signals.observed.emit(k, v),
            )
        except Exception:
            r = {}
        self.signals.finished.emit(r)


class Window(QMainWindow):
    def __init__(self, root=None, auto_refresh=True, demo=False):
        super().__init__()
        self.root = data_dir() if root is None else root
        self.settings = Settings.load(self.root)
        self.cache = Cache(self.root)
        self.snapshots = self.cache.load()
        self.demo = demo
        if demo:
            from .demo import snapshots

            self.settings = Settings()
            self.snapshots = snapshots()
            auto_refresh = False
        self.busy = False
        self.worker = None
        self.cards = []
        self.setWindowTitle("QuotaDeck • AI Usage")
        self.setMinimumSize(320, 270)
        self.resize(650, 690)
        self.setWindowFlag(
            Qt.WindowType.WindowStaysOnTopHint, self.settings.always_on_top
        )
        self.base = QWidget()
        self.base.setObjectName("base")
        self.setCentralWidget(self.base)
        outer = QVBoxLayout(self.base)
        outer.setContentsMargins(14, 12, 14, 10)
        outer.setSpacing(10)
        head = QHBoxLayout()
        branding = QVBoxLayout()
        self.brand = QLabel("QUOTA / DECK")
        self.brand.setObjectName("brand")
        self.subtitle = muted("")
        branding.addWidget(self.brand)
        branding.addWidget(self.subtitle)
        head.addLayout(branding, 1)
        self.refresh = QPushButton()
        self.refresh.setObjectName("primary")
        self.refresh.clicked.connect(self.refresh_now)
        head.addWidget(self.refresh)
        self.config = QToolButton()
        self.config.setText("⚙")
        self.config.setToolTip("Settings")
        self.config.clicked.connect(self.show_settings)
        head.addWidget(self.config)
        outer.addLayout(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.gridroot = QWidget()
        self.gridroot.setObjectName("base")
        self.grid = QGridLayout(self.gridroot)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        self.scroll.setWidget(self.gridroot)
        outer.addWidget(self.scroll, 1)
        self.footer = muted("")
        outer.addWidget(self.footer)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_now)
        self.timer.setInterval(self.settings.refresh_seconds * 1000)
        self.resized = QTimer(self)
        self.resized.setSingleShot(True)
        self.resized.timeout.connect(self.reflow)
        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(
                self.style().standardIcon(self.style().StandardPixmap.SP_ComputerIcon),
                self,
            )
            menu = QMenu(self)
            menu.addAction(
                "Show / Hide", lambda: self.hide() if self.isVisible() else self.show()
            )
            menu.addAction("Refresh", self.refresh_now)
            menu.addAction("Exit", self.close)
            self.tray.setContextMenu(menu)
            self.tray.show()
        self.update_text()
        self.redraw()
        if self.demo:
            self.brand.setText("QUOTA / DECK · DEMO")
            self.refresh.setEnabled(False)
            self.config.setEnabled(False)
            self.footer.setText("DEMO · sample telemetry · not live account data")
        if auto_refresh:
            self.timer.start()
            QTimer.singleShot(100, self.refresh_now)

    @property
    def text(self):
        return RU if self.settings.language == "ru" else EN

    def update_text(self):
        self.refresh.setText(self.text["refresh"])
        self.subtitle.setText(self.text["subtitle"])
        self.footer.setText(
            f"LOCAL ONLY · {self.settings.refresh_seconds}s · read-only"
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "resized"):
            self.resized.start(80)

    def reflow(self):
        columns = 2 if self.scroll.viewport().width() >= 650 else 1
        for row in range(self.grid.rowCount()):
            self.grid.setRowStretch(row, 0)
        for index, card in enumerate(self.cards):
            self.grid.addWidget(
                card, index // columns, index % columns, Qt.AlignmentFlag.AlignTop
            )
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1 if columns == 2 else 0)
        self.grid.setRowStretch((len(self.cards) + columns - 1) // columns, 1)

    def redraw(self):
        for card in self.cards:
            self.grid.removeWidget(card)
            card.deleteLater()
        self.cards = []
        for key in self.settings.enabled:
            if not self.settings.enabled[key]:
                continue
            snap = self.snapshots.get(
                key, unavailable(key, "pending", self.text["wait"])
            )
            self.cards.append(
                Card(self.gridroot, key, snap, self.settings.names[key], self.text)
            )
        if not self.cards:
            self.cards.append(muted(self.text["empty"]))
        self.reflow()

    @Slot(str, object)
    def _observed(self, key, snapshot):
        if snapshot.status != "ok" and key in self.cache.rows:
            snapshot = self.cache.rows[key].as_stale(snapshot.note)
        self.snapshots[key] = snapshot

    @Slot(object)
    def _finished(self, results):
        try:
            self.cache.update(results)
        except (OSError, ValueError, TypeError):
            logging.warning("cache_write_failed")
        self.busy = False
        self.refresh.setEnabled(True)
        self.config.setEnabled(True)
        self.footer.setText(
            f"{self.text['ready']} {datetime.now().strftime('%H:%M:%S')} · {self.settings.refresh_seconds}s · read-only"
        )
        self.redraw()
        self.worker = None

    def refresh_now(self):
        if self.busy or self.demo:
            return
        self.busy = True
        self.refresh.setEnabled(False)
        self.config.setEnabled(False)
        self.footer.setText(self.text["wait"])
        self.worker = Worker(self.settings, self.root)
        self.worker.signals.observed.connect(self._observed)
        self.worker.signals.finished.connect(self._finished)
        QThreadPool.globalInstance().start(self.worker)

    def show_settings(self):
        dialog = SettingsDialog(self, self.settings, self.root, self.text)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.setWindowFlag(
                Qt.WindowType.WindowStaysOnTopHint, self.settings.always_on_top
            )
            self.show()
            self.timer.setInterval(self.settings.refresh_seconds * 1000)
            self.update_text()
            self.redraw()
            self.refresh_now()

    def closeEvent(self, event):
        self.timer.stop()
        if self.tray:
            self.tray.hide()
        super().closeEvent(event)


def run(demo=False):
    root = data_dir()
    root.mkdir(parents=True, exist_ok=True)
    from logging.handlers import RotatingFileHandler

    handler = RotatingFileHandler(
        root / "app.log", maxBytes=200_000, backupCount=2, encoding="utf-8"
    )
    logging.basicConfig(
        level=logging.INFO,
        handlers=[handler],
        format="%(asctime)s %(levelname)s %(message)s",
    )
    logging.info("widget_start")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("QuotaDeck")
    app.setStyleSheet(STYLESHEET)
    window = Window(root, auto_refresh=not demo, demo=demo)
    window.show()
    return app.exec()
