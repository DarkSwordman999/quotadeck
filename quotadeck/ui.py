"""Responsive Qt desktop widget. The adapters run off the UI thread."""

from __future__ import annotations

from datetime import datetime
import logging
import time
import sys

from PySide6.QtCore import Qt, QObject, Signal, Slot, QRunnable, QThreadPool, QTimer, QLockFile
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
    QCompleter,
    QTabWidget,
    QSizeGrip,
)

from .model import Metric, unavailable
from .availability import quota_state, scoped_model_quotas, summarize
from .storage import Settings, Cache, Vault, data_dir, atomic_json, read_json
from .service import collect_all
from .telemetry import merge_observations
from .fcc_launch import start_observed_fcc
from .providers import retain_fcc_catalog
from .probe import eligible_scopes, reserve_manual_batch, run_probe, observer_live, record_probe_status, probe_results
from .claude_hook import install_hook, uninstall_hook

STYLESHEET = """
QMainWindow,QDialog,QWidget#base,QWidget#compact {background:#080809;color:#f1f1f2;}
QWidget {font-family:'Segoe UI', sans-serif;font-size:12px;color:#ededef;}
QLabel#brand {font-size:24px;font-weight:700;color:#fafafa;letter-spacing:1px;}
QLabel#miniBrand {font-size:13px;font-weight:800;color:#ff3b48;}
QLabel#miniTitle {font-size:13px;font-weight:700;color:#fafafa;}
QLabel#subtitle,QLabel#muted {color:#a7a7ad;font-size:11px;}
QLabel#cardTitle {font-size:16px;font-weight:600;color:#f5f5f6;}
QLabel#value {font-size:20px;font-weight:700;color:#ff414e;}
QLabel#miniValue {font-size:15px;font-weight:700;color:#ff414e;}
QLabel#summaryValue {font-size:25px;font-weight:700;color:#ffffff;}
QLabel#pill {font-size:10px;font-weight:700;padding:3px 8px;border-radius:4px;}
QFrame#card,QFrame#summaryBox {background:#101012;border:1px solid #252529;border-radius:6px;}
QFrame#miniGroup {background:transparent;border:0;border-bottom:1px solid #28282c;}
QFrame#compactShell {background:#0d0d0f;border:1px solid #37373c;border-top:2px solid #ff303d;border-radius:8px;}
QFrame#divider {background:#262629;border:0;max-height:1px;}
QPushButton,QToolButton {background:#19191c;border:1px solid #303036;color:#f0f0f1;
    border-radius:5px;padding:6px 10px;font-weight:600;}
QPushButton:hover,QToolButton:hover {background:#252528;border-color:#ff3441;}
QPushButton:pressed {background:#101011;}
QPushButton:disabled {background:#121214;color:#626267;border-color:#242426;}
QPushButton#primary {background:#bf1727;color:white;border-color:#ec2a38;}
QPushButton#primary:hover {background:#e32938;}
QPushButton#quotaSummary {background:#111113;border:1px solid #303036;border-left:3px solid #ff303d;
    border-radius:5px;text-align:left;padding:7px 9px;color:#e5e5e7;font-weight:600;}
QPushButton#quotaSummary:hover {background:#1a1a1d;border-color:#ff414e;}
QProgressBar {background:#2b292d;border:none;border-radius:3px;height:7px;max-height:7px;}
QProgressBar::chunk {background:#ff303f;border-radius:3px;}
QScrollArea {border:0;background:#080809;}
QScrollArea>QWidget>QWidget {background:#080809;}
QWidget#compactBody {background:#0d0d0f;}
QScrollBar:vertical {background:#141416;width:7px;border-radius:3px;margin:2px;}
QScrollBar::handle:vertical {background:#45454c;border-radius:3px;min-height:24px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QLineEdit,QSpinBox,QComboBox {background:#101012;border:1px solid #36363b;border-radius:5px;padding:7px;color:#efeff0;}
QTableWidget {background:#101012;alternate-background-color:#171719;gridline-color:#27272c;border:1px solid #252529;}
QHeaderView::section {background:#1b1b1e;color:#e5e5e7;padding:8px;border:0;}
QTabWidget::pane {border:0;}
QTabBar::tab {background:#111113;color:#a6a6ad;padding:9px 16px;border-bottom:2px solid #222225;}
QTabBar::tab:selected {color:#ffffff;border-bottom:2px solid #ff303f;}
QCheckBox {spacing:7px;}
QMenu {background:#171719;color:#ededee;}
QMenu::item:selected {background:#b91d2b;}
QSizeGrip {width:13px;height:13px;}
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
    "offline": "НЕТ ДАННЫХ",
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
    "offline": "NO DATA",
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
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setObjectName("muted")
    item.setWordWrap(True)
    return item


def model_key(row):
    # Display names are kept for compatibility with the earlier cached catalog;
    # provider IDs are available on fresh FCC data and used to disambiguate.
    return (row.provider_id or row.provider, row.model)


def fcc_rows(snapshot):
    rows=[r for r in snapshot.models if r.status in ("active","catalog")]
    return sorted(rows,key=lambda r:(r.provider.casefold(),r.model.casefold()))


def model_quota(snapshot,row):
    return scoped_model_quotas(snapshot,row)


def model_status(snapshot,row,text,controller=None,attempts=None):
    ru=is_ru(text)
    metrics=model_quota(snapshot,row)
    state=quota_state(snapshot,metrics)
    if state=="remaining": return "Есть остаток" if ru else "Remaining"
    if state=="exhausted": return "Исчерпан" if ru else "Exhausted"
    scope=row.provider_id+"/"+row.model
    if not snapshot.stale and any(m.kind=="unlimited" and m.scope==scope for m in snapshot.metrics):
        return "Без лимита" if ru else "Unlimited"
    if snapshot.stale: return "Кеш · нет связи" if ru else "Cached · offline"
    if metrics and any(m.expired() for m in metrics):
        return "Замер устарел" if ru else "Measurement expired"
    if row.status=="configured":return "Нет каталога" if ru else "No catalog"
    checks=attempts if attempts is not None else probe_results(controller.root) if controller else {}
    if scope in checks:
        status=checks[scope][0]
        if status==0 or (status>=400 and status!=429):
            return "Ошибка проверки" if ru else "Check failed"
        return "Проверено · лимит не сообщён" if ru else "Checked · no quota reported"
    if scope in eligible_scopes(snapshot,row.provider_id):
        return "Готов к проверке" if ru else "Ready to check"
    return "Провайдер не сообщает" if ru else "Provider does not report"


def quantity_text(metric,text,stale=False):
    if metric.unit=="tokens": return token_amount(metric,text,stale)
    historical=metric.observed_at is not None and (stale or metric.expired())
    if metric.expired() and not historical:return "— / —"
    prefix=("было " if is_ru(text) else "was ") if historical else ""
    unit=("запр." if is_ru(text) else "requests") if metric.unit=="requests" else metric.unit
    return prefix+human(metric.remaining,metric.unit)+" / "+human(metric.limit,metric.unit)+" "+unit


def quota_state_label(state,text):
    if is_ru(text):
        return {"remaining":"Есть остаток","exhausted":"Исчерпан","unknown":"Неизвестно"}[state]
    return {"remaining":"Reported remaining","exhausted":"Exhausted","unknown":"Unknown"}[state]


def availability_hint(controller,compact=False):
    a=summarize(controller.snapshots,controller.settings.enabled,controller.settings.names)
    ru=is_ru(controller.text)
    lines=[]
    if a.fully_exhausted:
        lines.append("Все лимиты исчерпаны" if ru else "All reported limits exhausted")
    elif a.all_confirmed_exhausted:
        lines.append("Все подтверждённые лимиты исчерпаны" if ru else "All confirmed quota scopes exhausted")
    if a.remaining:
        label="Есть остаток" if ru else "Reported remaining"
        lines.append(label+": "+", ".join(a.remaining[:3 if compact else 8]))
    if a.remaining_models:
        label="Модели с остатком" if ru else "Models with remaining quota"
        lines.append(label+": "+", ".join(a.remaining_models[:2 if compact else 8]))
    if a.exhausted and not a.all_confirmed_exhausted:
        lines.append(("Исчерпано окно: " if ru else "Exhausted window: ")+", ".join(a.exhausted[:3 if compact else 8]))
        if not a.remaining:
            lines.append("Нет подтверждённого доступного остатка" if ru else "No confirmed usable quota scope")
    if not a.remaining and not a.exhausted:
        lines.append("Нет подтверждённых данных о лимитах" if ru else "No confirmed quota data")
    if a.unknown or a.unknown_model_count or a.unknown_windows:
        lines.append((f"Неизвестно: {len(a.unknown)} источн./областей, {a.unknown_model_count} моделей" if ru
                      else f"Unknown: {len(a.unknown)} sources/scopes, {a.unknown_model_count} models"))
    return "\n".join(lines),bool(a.exhausted and not a.remaining)


def quota_summary_text(controller,compact=False):
    """Clickable, informative summary; no large action-only CTA."""
    ru=is_ru(controller.text)
    a=summarize(controller.snapshots,controller.settings.enabled,controller.settings.names)
    details=[]
    for key,enabled in controller.settings.enabled.items():
        snap=controller.snapshots.get(key)
        if not enabled or snap is None or snap.stale or snap.status!="ok":continue
        groups={}
        for m in snap.metrics:
            if m.kind=="quota":groups.setdefault(m.scope,[]).append(m)
        for scope,metrics in groups.items():
            if quota_state(snap,metrics)!="remaining":continue
            name={"codex":"Codex","claude":"Claude","fcc":"FCC"}.get(key,controller.settings.names.get(key,key))
            if scope not in ("account","codex","key"):name=scope
            values=[human(m.remaining_percent,"%") if m.remaining_percent is not None else human(m.remaining,m.unit) for m in metrics]
            values=[v for v in values if v!="—"]
            if values:details.append(name[:24]+" "+" · ".join(values[:2]))
    if a.all_confirmed_exhausted:
        first="Известные лимиты исчерпаны" if ru else "Known quotas exhausted"
    elif details:
        first=("Остаток: " if ru else "Remaining: ")+details[0]
        if len(details)>1:first+=f" · +{len(details)-1}"
    else:
        first="Остаток не подтверждён" if ru else "No confirmed remainder"
    if not compact and len(details)>1:first=("Остаток: " if ru else "Remaining: ")+"; ".join(details[:3])
    unknown=(f"{a.unknown_model_count} моделей без данных" if ru else f"{a.unknown_model_count} models unknown") if a.unknown_model_count else (f"{len(a.unknown)} без данных" if ru else f"{len(a.unknown)} unknown")
    exhausted=f"{len(a.exhausted)} исчерп." if ru else f"{len(a.exhausted)} exhausted"
    second=f"{exhausted} · {unknown} · "+("Детали ↗" if ru else "Details ↗")
    return first+"\n"+second


def source_unknown_reason(key,snap,text):
    ru=is_ru(text)
    if key=="fcc":
        return ("FCC не ответил; каталог из кеша" if ru else "FCC unreachable; cached catalog") if snap and snap.stale else (
            "FCC не публикует квоты моделей" if ru else "FCC does not expose model quotas") if snap and snap.status=="ok" else (
            "FCC не отвечает; обновите после запуска" if ru else "FCC unreachable; refresh after starting")
    if key=="claude":
        return "Нет свежего statusline-снимка" if ru else "No fresh statusline snapshot"
    if snap is None:return "Ожидает обновления" if ru else "Awaiting refresh"
    if snap.stale:return "Кеш: источник не ответил" if ru else "Cached: source did not refresh"
    return "Источник не сообщил лимит" if ru else "Source did not report quota"


class AvailabilityDialog(QDialog):
    """One obvious place for the remaining/blocked/unknown quota decision."""
    def __init__(self,controller):
        super().__init__(None)
        self.controller=controller
        self.setWindowTitle("QuotaDeck · "+("Что ещё доступно" if is_ru(controller.text) else "What remains"))
        self.setWindowFlag(Qt.WindowStaysOnTopHint,controller.settings.always_on_top)
        self.resize(820,550)
        self.setMinimumSize(580,360)
        layout=QVBoxLayout(self);layout.setContentsMargins(15,13,15,13);layout.setSpacing(10)
        ru=is_ru(controller.text)
        layout.addWidget(label_text(("Что ещё доступно" if ru else "What remains")+(" · DEMO" if controller.demo else ""),"brand"))
        layout.addWidget(muted("Остаток подтверждённых квот. Кеш, истёкшие окна и неизвестные лимиты не считаются доступными." if ru else
                               "Reported quota remainder. Cached, expired and unknown limits are not counted as available."))
        self.summary=label_text("","cardTitle");layout.addWidget(self.summary)
        self.tabs=QTabWidget()
        self.tables={}
        for state,title in (
            ("remaining","Есть остаток" if ru else "Reported remaining"),
            ("exhausted","Исчерпано" if ru else "Exhausted"),
            ("unknown","Неизвестно" if ru else "Unknown"),
        ):
            page=QWidget();v=QVBoxLayout(page);v.setContentsMargins(0,5,0,0)
            table=QTableWidget(0,5)
            table.setHorizontalHeaderLabels(["Источник / модель","Окно","Остаток","Статус","Сброс"] if ru else
                                             ["Source / model","Window","Remaining","Status","Reset"])
            table.setEditTriggers(QTableWidget.NoEditTriggers)
            table.setAlternatingRowColors(True)
            table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch)
            for i in (1,2,3,4):table.horizontalHeader().setSectionResizeMode(i,QHeaderView.ResizeToContents)
            table.verticalHeader().setVisible(False)
            empty=muted("")
            empty.setAlignment(Qt.AlignCenter)
            v.addWidget(empty,1)
            v.addWidget(table,1)
            self.tables[state]=(table,title,empty)
            self.tabs.addTab(page,title)
        layout.addWidget(self.tabs,1)
        footer=QHBoxLayout()
        self.fcc_button=QPushButton("Все модели FCC" if ru else "All FCC models")
        self.fcc_button.clicked.connect(self.open_fcc)
        footer.addWidget(self.fcc_button)
        refresh=QPushButton(controller.text["refresh"]);refresh.clicked.connect(controller.refresh_now)
        footer.addWidget(refresh);footer.addStretch()
        close=QPushButton(controller.text["close"]);close.clicked.connect(self.hide);footer.addWidget(close)
        layout.addLayout(footer)
        controller.telemetry_changed.connect(self.refresh)
        self.refresh()

    def open_fcc(self):
        snap=self.controller.snapshots.get("fcc")
        if snap:
            ModelDialog(self,snap,self.controller.text,self.controller).exec()

    def refresh(self):
        c=self.controller;ru=is_ru(c.text)
        hint,blocked=availability_hint(c)
        self.summary.setText(hint)
        self.summary.setStyleSheet("color:#ff414e;" if blocked else "")
        rows={"remaining":[],"exhausted":[],"unknown":[]}
        for key,on in c.settings.enabled.items():
            if not on:continue
            snap=c.snapshots.get(key)
            name=c.settings.names[key]
            groups={}
            if snap:
                for m in snap.metrics:
                    if m.kind=="quota":groups.setdefault(m.scope,[]).append(m)
            if not groups:
                n=len(fcc_rows(snap)) if snap and key=="fcc" else 0
                caption=f"{n} "+("моделей" if ru else "models") if n else "—"
                message=source_unknown_reason(key,snap,c.text)
                rows["unknown"].append((name,caption,"—",message,"—"))
            else:
                for scope,metrics in groups.items():
                    state=quota_state(snap,metrics)
                    label=name if scope in ("account","codex","key") else name+" · "+scope
                    for m in metrics:
                        current=snap.status=="ok" and not snap.stale and not m.expired()
                        if not current and m.observed_at is not None and m.remaining is not None:
                            value=("Было " if ru else "Was ")+human(m.remaining,m.unit)+" / "+human(m.limit,m.unit)+" "+m.unit
                        elif not current or m.remaining is None:value="—"
                        elif m.unit=="%":value=human(m.remaining,"%")
                        else:
                            value=human(m.remaining,m.unit)+" / "+human(m.limit,m.unit)+" "+m.unit
                            if m.remaining_percent is not None:value+=" ("+human(m.remaining_percent,"%")+")"
                        status=quota_state_label(state,c.text)
                        if state=="exhausted" and current and m.remaining is not None and m.remaining>0:
                            status="Другое окно исчерпано" if ru else "Another window exhausted"
                        if not current:status=(("Замер " if ru else "Observed ")+clock_text(m.observed_at)) if m.observed_at is not None else ("Кеш / истекло" if ru else "Cached / expired")
                        rows[state].append((label,title_for(m,c.text),value,status,clock_text(m.reset_at)))
                if key=="fcc":
                    count=sum(quota_state(snap,model_quota(snap,r))=="unknown" for r in fcc_rows(snap))
                    if count:
                        rows["unknown"].append((name,f"{count} "+("моделей" if ru else "models"),"—","Нет подтверждённой квоты" if ru else "No confirmed quota","—"))
        self.row_counts={state:len(data) for state,data in rows.items()}
        for index,state in enumerate(("remaining","exhausted","unknown")):
            table,title,empty=self.tables[state];data=rows[state]
            table.setVisible(bool(data));empty.setVisible(not data)
            empty.setText(({"remaining":"Нет подтверждённых остатков. Проверьте вкладку «Неизвестно».","exhausted":"Нет подтверждённых исчерпанных квот.","unknown":"Все отображаемые квоты известны."} if ru else
                           {"remaining":"No confirmed remaining quota. Check Unknown.","exhausted":"No confirmed exhausted quotas.","unknown":"All displayed quotas are known."})[state])
            table.setRowCount(len(data))
            for i,row in enumerate(data):
                for j,v in enumerate(row):
                    item=QTableWidgetItem(str(v))
                    if state=="exhausted" and j in (2,3):
                        from PySide6.QtGui import QColor
                        item.setForeground(QColor("#ff414e"))
                    table.setItem(i,j,item)
            self.tabs.setTabText(index,f"{title} · {len(data)}")
        self.fcc_button.setEnabled(bool(c.snapshots.get("fcc")))


class ModelDialog(QDialog):
    def __init__(self,parent,snapshot,text,controller=None):
        super().__init__(parent)
        self.snapshot=snapshot
        self.controller=controller
        self.rows=sorted(snapshot.models,key=lambda r:(r.provider.casefold(),r.model.casefold())) if snapshot.provider=="fcc" else list(snapshot.models)
        ru=is_ru(text)
        self.setWindowTitle("QuotaDeck — "+("Модели FCC" if ru and snapshot.provider=="fcc" else snapshot.provider))
        self.resize(1050,590)
        layout=QVBoxLayout(self)
        actual=len(fcc_rows(snapshot)) if snapshot.provider=="fcc" else len(self.rows)
        providers=len({r.provider_id or r.provider for r in self.rows})
        layout.addWidget(label_text(f"{text['models']} · {actual} · "+(f"Провайдеры {providers}" if ru else f"Providers {providers}"),"cardTitle"))
        layout.addWidget(muted(snapshot.note))
        if snapshot.provider=="fcc":
            layout.addWidget(muted("Осталось / всего — фактические данные провайдера. Серый замер устарел. «Провайдер не сообщает» не значит безлимит. Проверка по кнопке расходует квоту; фоновых проб нет." if ru else
                                   "Remaining / total is provider data. Gray measurements are expired. Not reported is not unlimited. Button-triggered tests consume quota; no background tests."))
        filters=QHBoxLayout()
        self.provider=QComboBox()
        self.provider.addItem("Все провайдеры" if ru else "All providers",None)
        for key,name in sorted({(r.provider_id or r.provider,r.provider) for r in self.rows},key=lambda p:p[1].casefold()):
            self.provider.addItem(name,key)
        filters.addWidget(self.provider,1)
        self.availability=QComboBox()
        self.availability.addItem("Все лимиты" if ru else "All quotas",None)
        for state in ("remaining","exhausted","unknown"):
            self.availability.addItem(quota_state_label(state,text),state)
        filters.addWidget(self.availability,1)
        self.search=QLineEdit();self.search.setPlaceholderText(text["search"])
        filters.addWidget(self.search,2);layout.addLayout(filters)
        self.table=QTableWidget(len(self.rows),7)
        self.table.setHorizontalHeaderLabels(["Провайдер","Модель","Маршрут","Статус лимита","Остаток %","Осталось / всего","Замер"] if ru else
                                             ["Provider","Model","Route","Quota status","Remaining %","Remaining / total","Measured"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setAlternatingRowColors(True)
        for i in [0,2,3,4,6]:
            self.table.horizontalHeader().setSectionResizeMode(i,QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(5,QHeaderView.Stretch)
        self.text = text
        self.populate_rows()
        layout.addWidget(self.table,1)
        self.provider.currentIndexChanged.connect(self.filter)
        self.availability.currentIndexChanged.connect(self.filter)
        self.search.textChanged.connect(self.filter)
        buttons=QHBoxLayout()
        self.count=muted("");buttons.addWidget(self.count,1)
        if controller and snapshot.provider=="fcc":
            self.probe_button=QPushButton("Проверить модель" if ru else "Check model")
            self.probe_button.clicked.connect(self.check_model)
            self.table.itemSelectionChanged.connect(self.update_probe_button)
            buttons.addWidget(self.probe_button)
            check_all=QPushButton("Проверить лимиты" if ru else "Check quotas")
            check_all.setObjectName("primary")
            check_all.clicked.connect(controller.check_limits)
            buttons.addWidget(check_all)
            select=QPushButton("Показать в виджете" if ru else "Show in widget")
            select.setObjectName("primary")
            select.clicked.connect(self.choose)
            self.table.cellDoubleClicked.connect(lambda *_:self.choose())
            buttons.addWidget(select)
        close=QPushButton(text["close"]);close.clicked.connect(self.accept);buttons.addWidget(close)
        layout.addLayout(buttons)
        self.filter()
        if controller and snapshot.provider=="fcc":
            controller.telemetry_changed.connect(self.sync_telemetry)
            self.update_probe_button()

    def sync_telemetry(self):
        current=self.controller.snapshots.get("fcc")
        if current is None:
            return
        selected=self.table.currentRow()
        current_key=model_key(self.rows[selected]) if 0<=selected<len(self.rows) else None
        self.snapshot=current
        updated=sorted(current.models,key=lambda r:(r.provider.casefold(),r.model.casefold()))
        if updated!=self.rows:
            self.rows=updated
            self.table.setRowCount(len(updated))
            provider=self.provider.currentData()
            self.provider.blockSignals(True)
            self.provider.clear()
            self.provider.addItem("Все провайдеры" if is_ru(self.text) else "All providers",None)
            for key,name in sorted({(r.provider_id or r.provider,r.provider) for r in updated},key=lambda p:p[1].casefold()):
                self.provider.addItem(name,key)
            self.provider.setCurrentIndex(max(0,self.provider.findData(provider)))
            self.provider.blockSignals(False)
        self.populate_rows()
        self.filter()
        if current_key:
            index=next((i for i,r in enumerate(self.rows) if model_key(r)==current_key),-1)
            if index>=0 and not self.table.isRowHidden(index): self.table.selectRow(index)
        self.update_probe_button()

    def populate_rows(self):
        snapshot=self.snapshot
        text=self.text
        ru=is_ru(text)
        attempts=probe_results(self.controller.root) if self.controller else {}
        for i,row in enumerate(self.rows):
            metrics=model_quota(snapshot,row)
            # Multiple windows cannot be combined into a single token balance.
            percent=" · ".join(f"{title_for(m,text)}: {metric_value(m,text,snapshot.stale)}" for m in metrics) if metrics else "—"
            tokens=" · ".join(f"{title_for(m,text)}: {quantity_text(m,text,snapshot.stale)}" for m in metrics) or "— / —"
            status={"active":"Текущий маршрут","catalog":"В каталоге","configured":"Каталог не получен"}.get(row.status,row.status) if ru else row.status
            state=quota_state(snapshot,metrics)
            model=("Каталог не получен" if ru else "No catalog") if row.status=="configured" else row.model
            qstatus=model_status(snapshot,row,text,self.controller,attempts) if snapshot.provider=="fcc" else quota_state_label(state,text)
            measured=max((m.observed_at for m in metrics if m.observed_at is not None),default=None)
            if measured is None and (row.provider_id+"/"+row.model) in attempts:
                measured=attempts[row.provider_id+"/"+row.model][1]
            for j,value in enumerate((row.provider,model,status,qstatus,percent,tokens,clock_text(measured))):
                item=QTableWidgetItem(value)
                if j>=3:item.setToolTip(" · ".join(m.note for m in metrics) or row.note)
                if j==3:
                    from PySide6.QtGui import QColor
                    item.setForeground(QColor("#ff414e" if state=="exhausted" else "#e8e8ec" if state=="remaining" else "#a1a1aa"))
                self.table.setItem(i,j,item)

    def filter(self,*_):
        q=self.search.text().casefold()
        provider=self.provider.currentData()
        state=self.availability.currentData()
        visible=0
        for i,row in enumerate(self.rows):
            hidden=(provider is not None and (row.provider_id or row.provider)!=provider) or q not in " ".join((row.provider,row.model,row.status,row.note)).casefold()
            if state is not None and quota_state(self.snapshot,model_quota(self.snapshot,row))!=state:
                hidden=True
            self.table.setRowHidden(i,hidden)
            visible+=not hidden
        self.count.setText(f"{visible} / {len(self.rows)}")

    def update_probe_button(self):
        if not hasattr(self,"probe_button"):return
        i=self.table.currentRow()
        candidate=self.rows[i] if 0<=i<len(self.rows) and not self.table.isRowHidden(i) else None
        scope=candidate.provider_id+"/"+candidate.model if candidate else ""
        busy=getattr(self,"_checking",False)
        supported=candidate is not None and scope in eligible_scopes(self.snapshot,candidate.provider_id)
        self.probe_button.setEnabled(bool(supported and not busy and observer_live(self.controller.root)))
        self.probe_button.setToolTip("Короткая проверка расходует квоту; доступно для поддерживаемых текстовых моделей" if is_ru(self.text) else "Short test consumes quota; supported text models only")

    def check_model(self):
        i=self.table.currentRow()
        if not 0<=i<len(self.rows) or self.table.isRowHidden(i) or not observer_live(self.controller.root):return
        row=self.rows[i];scope=row.provider_id+"/"+row.model
        if scope not in eligible_scopes(self.snapshot,row.provider_id):return
        ru=is_ru(self.text)
        if QMessageBox.question(self,"FCC",("Проверить "+scope+" одним коротким запросом? Расходуется квота провайдера; при платном тарифе возможны расходы.") if ru else ("Check "+scope+" with one short request? This consumes provider quota and may incur costs."))!=QMessageBox.StandardButton.Yes:return
        self._checking=True;self._check_started=time.time();self.update_probe_button()
        self._manual_worker=ManualProbeWorker(self.controller.root,self.controller.settings.fcc_port,scope)
        self._manual_worker.signals.finished.connect(self.probe_finished)
        QThreadPool.globalInstance().start(self._manual_worker)

    def probe_finished(self,status):
        self._checking=False
        self.controller.sync_observer()
        self.sync_telemetry()
        ru=is_ru(self.text)
        fresh=[m for m in self.snapshot.metrics if m.observed_at is not None and m.observed_at>=getattr(self,"_check_started",0)]
        if fresh:
            latest=max(fresh,key=lambda m:m.observed_at)
            self.count.setText(("Получен лимит: " if ru else "Quota reported: ")+latest.scope)
        else:
            self.count.setText(("Проверено · нет лимита в ответе" if ru else "Checked · no quota reported") if status else ("Нет ответа либо исчерпан бюджет проверок" if ru else "No response or test budget exhausted"))
        self.update_probe_button()

    def choose(self):
        i=self.table.currentRow()
        if self.controller is not None and 0<=i<len(self.rows) and not self.table.isRowHidden(i) and self.rows[i].status in ("active","catalog"):
            self.controller.set_fcc_selection(*model_key(self.rows[i]))
            self.accept()


class FCCPicker(QWidget):
    """Read-only model selection shared by dashboard and compact widget."""
    def __init__(self,controller,snapshot,text,compact=False):
        super().__init__()
        self.controller=controller
        self.snapshot=snapshot
        self.text=text
        self.rows=fcc_rows(snapshot)
        ru=is_ru(text)
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(4)
        head=QHBoxLayout()
        self.provider=QComboBox();self.provider.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.provider.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.provider.setMinimumContentsLength(8)
        self.provider.addItem("Текущий маршрут" if ru else "Current route","")
        for key,name in sorted({(r.provider_id or r.provider,r.provider) for r in snapshot.models},key=lambda p:p[1].casefold()):
            self.provider.addItem(name,key)
        head.addWidget(self.provider,1)
        all_button=QPushButton(f"{'Все модели и лимиты' if ru else 'All models and quotas'} · {len(self.rows)}")
        all_button.setToolTip("Полный список моделей / Full model list")
        all_button.clicked.connect(lambda:ModelDialog(self,snapshot,text,controller).exec())
        layout.addLayout(head);layout.addWidget(all_button)
        self.model=QComboBox();self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        self.model.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.model.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.model.setMinimumContentsLength(8)
        completer=self.model.completer()
        completer.setCompletionMode(QCompleter.PopupCompletion)
        completer.setFilterMode(Qt.MatchContains)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        layout.addWidget(self.model)
        self.detail=muted("");layout.addWidget(self.detail)
        self.quota_root=QWidget();self.quota_layout=QVBoxLayout(self.quota_root)
        self.quota_layout.setContentsMargins(0,0,0,0);self.quota_layout.setSpacing(3)
        layout.addWidget(self.quota_root)
        self.compact=compact
        self.provider.activated.connect(self.provider_selected)
        self.model.activated.connect(self.model_selected)
        controller.fcc_selection_changed.connect(self.sync)
        self.sync()

    def selected_row(self):
        pair=(self.controller.settings.fcc_display_provider,self.controller.settings.fcc_display_model)
        if pair[0]:
            return next((r for r in self.rows if model_key(r)==pair or (r.provider,r.model)==pair),None)
        return next((r for r in self.rows if r.status=="active"),None)

    def sync(self):
        ru=is_ru(self.text)
        row=self.selected_row()
        provider=self.controller.settings.fcc_display_provider
        # Older cached data use the display name; accept a fresh provider ID when present.
        if provider and row:provider=model_key(row)[0]
        self.provider.blockSignals(True);self.model.blockSignals(True)
        i=self.provider.findData(provider)
        if provider and i<0:
            self.provider.addItem(provider+" · "+("кеш" if ru else "cached"),provider);i=self.provider.count()-1
        self.provider.setCurrentIndex(max(0,i))
        self.model.clear()
        if provider:
            for r in self.rows:
                if (r.provider_id or r.provider)==provider:
                    self.model.addItem(r.model,r.model)
            selected=self.controller.settings.fcc_display_model
            j=self.model.findData(selected)
            if selected and j<0:self.model.addItem(selected,selected);j=self.model.count()-1
            if j>=0:self.model.setCurrentIndex(j)
            self.model.setEnabled(self.model.count()>0);self.model.show()
            if not self.model.count():
                self.model.setPlaceholderText("Каталог не получен" if ru else "No catalog")
        else:
            self.model.setEnabled(False);self.model.hide()
        self.provider.blockSignals(False);self.model.blockSignals(False)
        if row:
            caption=("Выбранная модель" if ru else "Viewed model") if provider else ("Текущий маршрут" if ru else "Current route")
            self.detail.setText(f"{caption}: {row.provider} / {row.model} · {model_status(self.snapshot,row,self.text,self.controller)}")
        elif provider:
            self.detail.setText(("Каталог моделей не получен" if ru else "Model catalog not received") if not self.controller.settings.fcc_display_model else ("Модель не найдена в текущем каталоге" if ru else "Model missing from current catalog"))
        else:self.detail.setText(source_model(self.snapshot,self.text))
        while self.quota_layout.count():
            item=self.quota_layout.takeAt(0)
            if item.widget():item.widget().deleteLater()
        metrics=model_quota(self.snapshot,row) if row else []
        if not metrics and self.compact:
            supported=row is not None and row.provider_id in {"groq","sambanova","mistral"}
            reason=("Ожидается ответ провайдера с лимитами" if ru else "Awaiting provider rate-limit headers") if supported else ("Провайдер не сообщил остаток" if ru else "Provider has not reported remaining quota")
            self.quota_layout.addWidget(muted(reason+(" · токены — / —" if ru else " · tokens — / —")))
        else:
            if not metrics:
                metrics=[Metric("Квота модели" if ru else "Model quota")]
            for m in metrics:self.quota_layout.addWidget(metric_widget(m,self.text,self.snapshot.stale,compact=self.compact))
            if self.compact and any(m.valid_until is not None for m in metrics):
                self.quota_layout.addWidget(muted("По последнему запросу · возможен общий пул" if ru else "Last request · possible shared pool"))
            if not any(m.unit.lower()=="tokens" for m in metrics) and self.compact:
                self.quota_layout.addWidget(muted("Токены: — / —" if ru else "Tokens: — / —"))

        candidates=[m for m in self.snapshot.metrics if m.kind=="quota" and m.observed_at is not None]
        if candidates:
            latest=max(candidates,key=lambda m:m.observed_at)
            selected_scope=(row.provider_id+"/"+row.model) if row and row.provider_id else ""
            if latest.scope!=selected_scope:
                caption=("Последний замер · " if ru else "Latest measurement · ")+latest.scope
                self.quota_layout.addWidget(label_text(caption,"miniTitle" if self.compact else "cardTitle"))
                for item in candidates:
                    if item.scope==latest.scope:
                        self.quota_layout.addWidget(metric_widget(item,self.text,self.snapshot.stale,compact=self.compact))
                self.quota_layout.addWidget(muted("Относится к фактическому маршруту запроса; пул может быть общим." if ru else "Actual upstream route; pool may be shared."))

    def provider_selected(self,index):
        provider=self.provider.itemData(index) or ""
        if not provider:self.controller.set_fcc_selection("","");return
        row=next((r for r in self.rows if (r.provider_id or r.provider)==provider),None)
        if row:self.controller.set_fcc_selection(*model_key(row))
        else:self.controller.set_fcc_selection(provider,"")

    def model_selected(self,index):
        model=self.model.itemData(index)
        provider=self.provider.currentData()
        if provider and model:self.controller.set_fcc_selection(provider,model)


def label_text(value, name=None):
    item = QLabel(str(value))
    item.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        item.setObjectName(name)
    item.setWordWrap(True)
    return item


def is_ru(text):
    return text is RU


def title_for(metric, text):
    if not is_ru(text):
        return metric.title
    return {
        "5h window":"5 часов", "7d window":"7 дней",
        "Context window":"Контекст модели",
        "Gateway spend":"Расходы шлюза",
        "Current input tokens":"Входные токены",
        "Cache creation tokens":"Запись кеша",
        "Cache read tokens":"Чтение кеша",
        "Last response output tokens":"Выход последнего ответа",
    }.get(metric.title,metric.title)


def source_model(snapshot, text):
    if snapshot.active_model and snapshot.active_model not in {"unknown","current model"}:
        prefix=("Маршрут: " if is_ru(text) else "Route: ") if snapshot.provider=="fcc" else ("Модель: " if is_ru(text) else "Model: ")
        return prefix+snapshot.active_model
    active = [r for r in snapshot.models if r.status == "active"]
    if active:
        return " · ".join(f"{r.provider} / {r.model}" for r in active[:2])
    if snapshot.provider == "codex":
        return "Общий лимит аккаунта" if is_ru(text) else "Shared account quota"
    return "Модель не сообщена" if is_ru(text) else "Model not reported"


def token_amount(metric, text, stale=False):
    """Only show a denominator when the provider supplies an actual token count."""
    historical=metric.observed_at is not None and (stale or metric.expired())
    if metric.expired() and not historical:
        return "— / —"
    if metric.unit.lower() != "tokens":
        return "— / —"
    if metric.kind in ("quota","context"):
        prefix=("было " if is_ru(text) else "was ") if historical else ""
        return prefix+f"{human(metric.remaining,'tokens')} / {human(metric.limit,'tokens')}"
    if metric.kind == "usage":
        return f"{human(metric.used,'tokens')} / —"
    return "— / —"


def metric_value(metric, text, stale=False):
    if metric.observed_at is not None and (stale or metric.expired()):
        return ("было " if is_ru(text) else "was ")+human(metric.remaining_percent,"%")
    if metric.expired():
        return "—"
    if metric.kind in ("quota","context"):
        return human(metric.remaining_percent,"%")
    if metric.kind=="usage":
        return human(metric.used,metric.unit)
    if metric.kind=="catalog":
        return str(int(metric.used or 0))
    if metric.kind=="unlimited":
        return "∞"
    return "—"


def progress(metric, stale=False):
    """An empty neutral track is unknown, never 0% or an indeterminate animation."""
    bar=QProgressBar()
    bar.setRange(0,1000)
    historical=metric.observed_at is not None and (stale or metric.expired())
    percent=metric.remaining_percent if not metric.expired() or historical else None
    bar.setValue(round(percent*10) if percent is not None else 0)
    bar.setTextVisible(False)
    bar.setProperty("quotaKnown",percent is not None and not historical)
    if stale or historical:
        bar.setStyleSheet("QProgressBar::chunk{background:#77777f;border-radius:3px;}")
    if percent is None:
        bar.setToolTip("Unknown / Нет данных")
    return bar


def metric_widget(metric: Metric,text,stale=False,compact=False):
    box=QWidget()
    layout=QVBoxLayout(box)
    layout.setContentsMargins(0,0,0,0)
    layout.setSpacing(3 if compact else 5)
    ru=is_ru(text)
    line=QHBoxLayout()
    name=title_for(metric,text)
    if metric.kind=="quota" and not stale and not metric.expired() and metric.remaining==0:
        name+=" · "+("исчерпан" if ru else "exhausted")
    if metric.scope not in ("account","current session","codex") and metric.kind != "catalog":
        name += " · " + metric.scope
    if metric.kind=="context":
        name += " · " + ("не квота" if ru else "not quota")
    line.addWidget(label_text(name),1)
    number=label_text(metric_value(metric,text,stale),"miniValue" if compact else "value")
    if metric.observed_at is not None and (stale or metric.expired()):
        number.setStyleSheet("color:#a7a7ad;")
    number.setAlignment(Qt.AlignRight)
    line.addWidget(number)
    layout.addLayout(line)
    if metric.kind in ("quota","context","unknown") or compact:
        layout.addWidget(progress(metric,stale))
    if metric.unit.lower()=="tokens" or (not compact and metric.kind in ("quota","context","unknown")):
        count=token_amount(metric,text,stale)
        if metric.unit.lower()=="tokens":
            desc=("Токены: " if ru else "Tokens: ")+count
            if metric.kind == "usage":
                desc += " · " + ("использовано" if ru else "used")
            else:
                desc += " · " + ("остаток / всего" if ru else "remaining / total")
        else:
            desc=("Токены: — / —" if ru else "Tokens: — / —")
        layout.addWidget(muted(desc))
    if metric.kind=="quota" and metric.unit=="requests" and compact:
        historical=metric.observed_at is not None and (stale or metric.expired())
        if not metric.expired() or historical:
            count=f"{human(metric.remaining,metric.unit)} / {human(metric.limit,metric.unit)}"
            layout.addWidget(muted(("Запросы: " if ru else "Requests: ")+(("было " if ru else "was ") if historical else "")+count))
    if metric.observed_at is not None:
        layout.addWidget(muted(("Замер " if ru else "Observed ")+clock_text(metric.observed_at)
                               +(" · устарел" if ru else " · expired") if stale or metric.expired()
                               else ("Замер " if ru else "Observed ")+clock_text(metric.observed_at)))
    if not compact:
        if metric.expired():
            layout.addWidget(muted(text["expired"]))
        else:
            bits=[]
            if metric.kind in ("quota","context") and metric.unit not in ("%","tokens"):
                bits.append(("Остаток " if ru else "Remaining ")+human(metric.remaining,metric.unit)+
                            " / "+human(metric.limit,metric.unit)+" "+metric.unit)
            if metric.kind in ("quota","context") and metric.used is not None:
                bits.append(("Использовано " if ru else "Used ")+human(metric.used,metric.unit)+
                            ("" if metric.unit=="%" else " "+metric.unit))
            if metric.kind=="usage":
                bits.append(("Измеренное потребление" if ru else "Measured usage")+" · "+metric.unit)
            if metric.kind=="catalog":
                bits.append(text["unknown_limit"])
            if metric.reset_at:
                bits.append(("Сброс " if ru else "Reset ")+clock_text(metric.reset_at))
            if metric.scope:
                bits.append((text["scope"]+": ")+metric.scope)
            if metric.note:
                bits.append(metric.note)
            if bits:
                layout.addWidget(muted(" · ".join(bits)))
    return box


def status_label(snapshot,text):
    if snapshot.stale:
        return text["stale"]
    return text["online"] if snapshot.status=="ok" else text["offline"]


class Card(QFrame):
    def __init__(self,parent,key,snapshot,name,text,controller=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setMinimumWidth(225)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(15,13,15,13)
        layout.setSpacing(10)
        head=QHBoxLayout()
        head.addWidget(label_text(name,"cardTitle"),1)
        status=label_text(status_label(snapshot,text),"pill")
        status.setStyleSheet("QLabel#pill{background:#25171b;color:#ff8790;}" if snapshot.status!="ok" or snapshot.stale else
                             "QLabel#pill{background:#27272b;color:#eeeeef;}")
        head.addWidget(status)
        layout.addLayout(head)
        layout.addWidget(muted(source_model(snapshot,text)+(f" · {snapshot.plan}" if snapshot.plan else "")))
        layout.addWidget(muted(snapshot.note))
        if key=="fcc" and controller:
            self.fcc_picker=FCCPicker(controller,snapshot,text)
            layout.addWidget(self.fcc_picker)
        for metric in snapshot.metrics:
            divider=QFrame();divider.setObjectName("divider");divider.setFixedHeight(1)
            layout.addWidget(divider)
            layout.addWidget(metric_widget(metric,text,snapshot.stale))
        if not snapshot.metrics:
            layout.addWidget(metric_widget(Metric(text["unknown_limit"]),text,snapshot.stale))
        footer=QHBoxLayout()
        footer.addWidget(muted(f"{text['live_note']}: {clock_text(snapshot.observed_at)} · {snapshot.source}"),1)
        if snapshot.models:
            button=QPushButton(f"{text['models']} · {len(snapshot.models)}")
            button.clicked.connect(lambda:ModelDialog(self,snapshot,text,controller).exec())
            footer.addWidget(button)
        layout.addLayout(footer)


class CompactWidget(QWidget):
    """Actual independent frameless desktop widget, no taskbar entry, shared data."""
    def __init__(self, controller):
        flags=Qt.Tool|Qt.FramelessWindowHint
        if controller.settings.always_on_top:
            flags|=Qt.WindowStaysOnTopHint
        super().__init__(None,flags)
        self.controller=controller
        self.setObjectName("compact")
        self.setWindowTitle("QuotaDeck · Widget")
        self.setMinimumSize(250,160)
        self.resize(320,475)
        outer=QVBoxLayout(self);outer.setContentsMargins(0,0,0,0)
        shell=QFrame();shell.setObjectName("compactShell")
        outer.addWidget(shell)
        layout=QVBoxLayout(shell);layout.setContentsMargins(10,8,10,5);layout.setSpacing(7)
        head=QHBoxLayout()
        self.title=label_text("QUOTADECK","miniBrand")
        self.title.setCursor(Qt.SizeAllCursor)
        self.title.installEventFilter(self)
        head.addWidget(self.title,1)
        self.open_button=QToolButton();self.open_button.setText("↗")
        self.open_button.setToolTip("Dashboard / Подробное окно")
        self.open_button.clicked.connect(controller.show_dashboard)
        head.addWidget(self.open_button)
        refresh=QToolButton();refresh.setText("↻");refresh.setToolTip("Refresh / Обновить")
        refresh.clicked.connect(controller.refresh_now);head.addWidget(refresh)
        hide=QToolButton();hide.setText("×");hide.setToolTip("Hide / Свернуть")
        hide.clicked.connect(self.hide_widget);head.addWidget(hide)
        layout.addLayout(head)
        self.availability_button=QPushButton()
        self.availability_button.setObjectName("quotaSummary")
        self.availability_button.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.availability_button.clicked.connect(controller.show_availability)
        layout.addWidget(self.availability_button)
        self.check_button=QPushButton("Проверить лимиты" if is_ru(controller.text) else "Check quotas")
        self.check_button.setObjectName("primary")
        self.check_button.setToolTip("Ручная проверка FCC / Manual FCC quota check")
        self.check_button.clicked.connect(controller.check_limits)
        layout.addWidget(self.check_button)
        self.quota_hint=muted("")
        self.quota_hint.hide()
        layout.addWidget(self.quota_hint)
        self.scroll=QScrollArea();self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body=QWidget();self.body.setObjectName("compactBody")
        self.rows=QVBoxLayout(self.body);self.rows.setContentsMargins(0,0,2,0);self.rows.setSpacing(4)
        self.scroll.setWidget(self.body);layout.addWidget(self.scroll,1)
        footer=QHBoxLayout();self.state=muted("");footer.addWidget(self.state,1)
        footer.addWidget(QSizeGrip(self));layout.addLayout(footer)
        self.drag=None
        self.positioned=False
        self.geometry_timer=QTimer(self)
        self.geometry_timer.setSingleShot(True)
        self.geometry_timer.timeout.connect(self.save_layout)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.menu)
        self.redraw()

    def eventFilter(self,obj,event):
        from PySide6.QtCore import QEvent
        if obj is self.title:
            if event.type()==QEvent.MouseButtonDblClick:
                self.controller.show_dashboard();return True
            if event.type()==QEvent.MouseButtonPress and event.button()==Qt.LeftButton:
                self.drag=event.globalPosition().toPoint()-self.frameGeometry().topLeft();return True
            if event.type()==QEvent.MouseMove and self.drag is not None:
                self.move(event.globalPosition().toPoint()-self.drag);return True
            if event.type()==QEvent.MouseButtonRelease:
                self.drag=None;return True
        return super().eventFilter(obj,event)

    def start_position(self):
        if self.positioned:return
        screen=QApplication.primaryScreen()
        if screen:
            area=screen.availableGeometry()
            saved=None
            if not self.controller.demo:
                try:
                    d=read_json(self.controller.root/"widget-layout.json",1000)
                    if isinstance(d,dict) and all(type(d.get(k)) is int for k in ("x","y","width","height")):
                        saved=d
                except (OSError,ValueError,TypeError):
                    pass
            if saved:
                # Restore on a currently connected screen; never strand the panel off-screen.
                from PySide6.QtCore import QPoint
                target=QApplication.screenAt(QPoint(saved["x"]+10,saved["y"]+10))
                if target:area=target.availableGeometry()
                self.resize(max(250,min(saved["width"],area.width()-16)),
                            max(160,min(saved["height"],area.height()-16)))
                self.move(max(area.left(),min(saved["x"],area.right()-self.width()+1)),
                          max(area.top(),min(saved["y"],area.bottom()-self.height()+1)))
            else:
                self.resize(min(self.width(),max(250,area.width()-36)), min(self.height(),max(160,area.height()-36)))
                self.move(area.right()-self.width()-18,area.top()+18)
        self.positioned=True

    def moveEvent(self,event):
        super().moveEvent(event)
        if getattr(self,"positioned",False):self.geometry_timer.start(250)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if getattr(self,"positioned",False):self.geometry_timer.start(250)

    def save_layout(self):
        if self.controller.demo or not self.positioned:return
        try:
            atomic_json(self.controller.root/"widget-layout.json",{
                "x":self.x(),"y":self.y(),"width":self.width(),"height":self.height()})
        except (OSError,ValueError):
            logging.warning("widget_layout_write_failed")

    def hide_widget(self):
        self.save_layout()
        self.hide()
        if not self.controller.tray and not self.controller.isVisible():
            self.controller.show_dashboard()

    def menu(self,point):
        m=QMenu(self)
        m.addAction("Что ещё доступно / What remains",self.controller.show_availability)
        m.addAction("Dashboard / Подробно",self.controller.show_dashboard)
        m.addAction("Refresh / Обновить",self.controller.refresh_now)
        m.addAction("Exit / Выход",self.controller.quit_app)
        m.exec(self.mapToGlobal(point))

    def redraw(self):
        while self.rows.count():
            item=self.rows.takeAt(0)
            if item.widget():item.widget().deleteLater()
        c=self.controller;text=c.text;ru=is_ru(text)
        self.check_button.setText("Проверить лимиты" if ru else "Check quotas")
        self.check_button.setVisible(c.settings.enabled.get("fcc",False))
        self.check_button.setEnabled(not getattr(c,"_checking_limits",False))
        self.availability_button.setText(quota_summary_text(c,compact=True))
        self.availability_button.setToolTip(availability_hint(c)[0])
        for key,enabled in c.settings.enabled.items():
            if not enabled:continue
            snap=c.snapshots.get(key,unavailable(key,"pending",text["wait"]))
            group=QFrame();group.setObjectName("miniGroup")
            gl=QVBoxLayout(group);gl.setContentsMargins(4,4,4,7);gl.setSpacing(3)
            title=QHBoxLayout()
            title.addWidget(label_text(c.settings.names[key],"miniTitle"),1)
            if snap.stale or snap.status!="ok":
                title.addWidget(label_text(status_label(snap,text),"pill"))
            gl.addLayout(title)
            if key=="fcc":
                gl.addWidget(FCCPicker(c,snap,text,compact=True))
                self.rows.addWidget(group)
                continue
            gl.addWidget(muted(source_model(snap,text)))
            candidates=[m for m in snap.metrics if m.kind in ("quota","context")]
            if not candidates:
                candidates=[m for m in snap.metrics if m.kind=="usage" and m.unit.lower()=="tokens"]
            if not candidates:
                gl.addWidget(muted(source_unknown_reason(key,snap,text)+" · "+("токены — / —" if ru else "tokens — / —")))
                self.rows.addWidget(group)
                continue
            for m in candidates[:6]:
                gl.addWidget(metric_widget(m,text,snap.stale,compact=True))
            if any(m.unit.lower()!="tokens" for m in candidates):
                gl.addWidget(muted("Квота в токенах: — / —" if ru else "Token quota: — / —"))
            if len(candidates)>6:gl.addWidget(muted(f"+{len(candidates)-6} · "+("в окне" if ru else "in dashboard")))
            self.rows.addWidget(group)
        self.rows.addStretch()
        hint,blocked=availability_hint(c,compact=True)
        self.quota_hint.setText(hint)
        self.quota_hint.setStyleSheet("color:#ff414e;font-weight:600;" if blocked else "")
        self.title.setText("QUOTADECK · DEMO" if c.demo else "QUOTADECK")
        self.state.setText("DEMO" if c.demo else ("Обновление…" if c.busy and ru else "Refreshing…" if c.busy else
                           "Локально · остаток" if ru else "Local · remaining"))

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
        observe = QPushButton("Запустить FCC с учётом квот" if is_ru(text) else "Start FCC with quota observation")
        observe.setToolTip("Only normal traffic, no extra inference or credentials copied.")
        observe.clicked.connect(self._observe_fcc)
        layout.addWidget(observe)
        layout.addWidget(muted("Groq · SambaNova · Mistral: реальные заголовки обычных запросов, если провайдер их публикует. Срок актуальности до 60 секунд." if is_ru(text) else "Groq · SambaNova · Mistral: actual headers on normal traffic, when provided; freshness up to 60 seconds."))
        save = QPushButton(text["apply"])
        save.setObjectName("primary")
        save.clicked.connect(self._save)
        layout.addWidget(save)

    def _observe_fcc(self):
        try:
            self._observer_process = start_observed_fcc(self.port.value())
            QTimer.singleShot(8000,self._check_fcc_started)
            if self.parent() and hasattr(self.parent(),"refresh_now"):
                QTimer.singleShot(8000,self.parent().refresh_now)
            QMessageBox.information(self,"FCC","FCC запускается штатно. Следующие обычные запросы могут дать реальные остатки. Лимиты не суммируются; общий пул может быть совместным." if is_ru(self.text) else "FCC is starting normally. Subsequent requests may expose real rate-limit windows. Pools can be shared.")
        except (OSError,ValueError,RuntimeError) as error:
            QMessageBox.warning(self,"FCC",str(error)[:200])

    def _check_fcc_started(self):
        if self._observer_process.poll() is not None:
            QMessageBox.warning(self,"FCC","FCC не запустился. Проверьте конфигурацию FCC; квоты не могут быть получены." if is_ru(self.text) else "FCC failed to start. Check the FCC configuration; quotas cannot be collected.")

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


class ManualProbeSignals(QObject):
    finished=Signal(int)


class ManualProbeWorker(QRunnable):
    def __init__(self,root,port,scope):
        super().__init__()
        self.root=root;self.port=port;self.scope=scope
        self.signals=ManualProbeSignals()
    def run(self):
        status=0
        try:
            scopes=reserve_manual_batch(self.root,(self.scope,),max_per_click=1)
            if scopes:
                try:status=run_probe(self.port,self.scope)
                finally:record_probe_status(self.root,self.scope,status)
        except Exception:
            logging.warning("fcc_manual_probe_failed")
        self.signals.finished.emit(status)


class BatchProbeWorker(QRunnable):
    def __init__(self,root,port,scopes):
        super().__init__()
        self.root=root;self.port=port;self.scopes=scopes
        self.signals=ManualProbeSignals()
    def run(self):
        count=0
        try:
            reserved=reserve_manual_batch(self.root,self.scopes)
            for scope in reserved:
                count+=1
                status=0
                try:status=run_probe(self.port,scope)
                except Exception:logging.warning("fcc_batch_probe_failed")
                finally:record_probe_status(self.root,scope,status)
        except Exception:
            logging.warning("fcc_batch_reservation_failed")
        self.signals.finished.emit(count)


class Window(QMainWindow):
    fcc_selection_changed=Signal()
    telemetry_changed=Signal()
    def __init__(self, root=None, auto_refresh=True, demo=False):
        super().__init__()
        self.root = data_dir() if root is None else root
        self.settings = Settings.load(self.root)
        self.cache = Cache(self.root)
        self.snapshots = self.cache.load()
        self._fcc_base = self.snapshots.get('fcc')
        self._telemetry_signature = None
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
        self.setMinimumSize(420, 320)
        self.resize(920, 660)
        self.closing = False
        self.availability_dialog=None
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
        self.brand = QLabel("QUOTADECK")
        self.brand.setObjectName("brand")
        self.subtitle = muted("")
        branding.addWidget(self.brand)
        branding.addWidget(self.subtitle)
        head.addLayout(branding, 1)
        self.refresh = QPushButton()
        self.refresh.clicked.connect(self.refresh_now)
        self.check_button=QPushButton("Проверить лимиты" if is_ru(self.text) else "Check quotas")
        self.check_button.setObjectName("primary")
        self.check_button.clicked.connect(self.check_limits)
        head.addWidget(self.refresh)
        self.widget_button=QToolButton()
        self.widget_button.setText("▤")
        self.widget_button.setToolTip("Show / hide widget · Показать / скрыть виджет")
        self.widget_button.clicked.connect(self.toggle_widget)
        head.addWidget(self.widget_button)
        self.config = QToolButton()
        self.config.setText("⚙")
        self.config.setToolTip("Settings")
        self.config.clicked.connect(self.show_settings)
        head.addWidget(self.config)
        outer.addLayout(head)
        stats=QHBoxLayout()
        self.stat_values=[]
        self.stat_labels=[]
        for _ in range(3):
            block=QFrame();block.setObjectName("summaryBox")
            box=QVBoxLayout(block);box.setContentsMargins(10,8,10,8)
            caption=muted("");value=label_text("—","summaryValue")
            box.addWidget(caption);box.addWidget(value)
            self.stat_values.append(value);self.stat_labels.append(caption)
            stats.addWidget(block,1)
        outer.addLayout(stats)
        self.availability_button=QPushButton()
        self.availability_button.setObjectName("quotaSummary")
        self.availability_button.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.availability_button.clicked.connect(self.show_availability)
        outer.addWidget(self.availability_button)
        outer.addWidget(self.check_button)
        self.quota_hint=muted("")
        self.quota_hint.hide()
        outer.addWidget(self.quota_hint)
        self.tabs=QTabWidget()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.gridroot = QWidget()
        self.gridroot.setObjectName("base")
        self.grid = QGridLayout(self.gridroot)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        self.scroll.setWidget(self.gridroot)
        self.tabs.addTab(self.scroll,"")
        models_page=QWidget();ml=QVBoxLayout(models_page);ml.setContentsMargins(0,8,0,0)
        self.model_search=QLineEdit();ml.addWidget(self.model_search)
        self.models_table=QTableWidget(0,4)
        self.models_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.models_table.setAlternatingRowColors(True)
        self.models_table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeToContents)
        self.models_table.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
        self.models_table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeToContents)
        self.models_table.horizontalHeader().setSectionResizeMode(3,QHeaderView.Stretch)
        self.model_search.textChanged.connect(self.filter_models)
        ml.addWidget(self.models_table,1)
        self.tabs.addTab(models_page,"")
        outer.addWidget(self.tabs,1)
        self.footer = muted("")
        outer.addWidget(self.footer)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_now)
        self.timer.setInterval(self.settings.refresh_seconds * 1000)
        self.observer_timer = QTimer(self)
        self.observer_timer.setInterval(3000)
        self.observer_timer.timeout.connect(self.sync_observer)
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
            menu.addAction("Что ещё доступно / What remains", self.show_availability)
            menu.addAction("Dashboard / Подробно", self.show_dashboard)
            menu.addAction("Widget / Виджет", self.toggle_widget)
            menu.addAction("Refresh / Обновить", self.refresh_now)
            menu.addAction("Exit / Выход", self.quit_app)
            self.tray.activated.connect(lambda reason:self.show_dashboard() if reason==QSystemTrayIcon.ActivationReason.DoubleClick else None)
            self.tray.setContextMenu(menu)
            self.tray.show()
        self.update_text()
        self.redraw()
        self.compact=CompactWidget(self)
        self.compact.hide()
        if self.demo:
            self.brand.setText("QUOTADECK · DEMO")
            self.refresh.setEnabled(False)
            self.config.setEnabled(False)
            self.footer.setText("DEMO · sample telemetry · not live account data")
        if auto_refresh:
            self.timer.start()
            self.observer_timer.start()
            QTimer.singleShot(100, self.refresh_now)

    @property
    def text(self):
        return RU if self.settings.language == "ru" else EN

    def update_text(self):
        self.refresh.setText(self.text["refresh"])
        self.subtitle.setText(self.text["subtitle"])
        ru=self.text is RU
        self.availability_button.setText(quota_summary_text(self))
        self.tabs.setTabText(0,"Обзор квот" if ru else "Quota overview")
        self.tabs.setTabText(1,"Все модели" if ru else "All models")
        self.model_search.setPlaceholderText(self.text["search"])
        self.models_table.setHorizontalHeaderLabels(["Источник","Модель","Статус","Квота"] if ru else ["Source","Model","Status","Quota"])
        for item, caption in zip(self.stat_labels,["ИСТОЧНИКИ","МОДЕЛИ","КВОТЫ С %"] if ru else ["SOURCES","MODELS","KNOWN QUOTAS"]):
            item.setText(caption)
        self.footer.setText(
            f"LOCAL ONLY · {self.settings.refresh_seconds}s · read-only"
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "resized"):
            self.resized.start(80)

    def reflow(self):
        columns = 2 if self.scroll.viewport().width() >= 760 else 1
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
                Card(self.gridroot, key, snap, self.settings.names[key], self.text,self)
            )
        if not self.cards:
            self.cards.append(muted(self.text["empty"]))
        self.reflow()
        self.update_summary()
        self.update_models()
        hint,blocked=availability_hint(self)
        self.quota_hint.setText(hint)
        self.availability_button.setText(quota_summary_text(self))
        self.availability_button.setToolTip(hint)
        if hasattr(self,"compact"):
            self.compact.redraw()
        self.telemetry_changed.emit()

    def show_availability(self):
        if self.availability_dialog is None:
            self.availability_dialog=AvailabilityDialog(self)
        self.availability_dialog.refresh()
        counts=self.availability_dialog.row_counts
        self.availability_dialog.tabs.setCurrentIndex(0 if counts["remaining"] else 1 if counts["exhausted"] else 2)
        self.availability_dialog.show()
        self.availability_dialog.raise_()
        self.availability_dialog.activateWindow()

    def set_fcc_selection(self,provider,model):
        if (provider,model)==(self.settings.fcc_display_provider,self.settings.fcc_display_model):return
        self.settings.fcc_display_provider=provider
        self.settings.fcc_display_model=model
        if not self.demo:
            try:self.settings.save(self.root)
            except (OSError,ValueError):logging.warning("fcc_display_selection_write_failed")
        self.fcc_selection_changed.emit()

    def update_summary(self):
        enabled=[s for k,s in self.snapshots.items() if self.settings.enabled.get(k)]
        live=sum(s.status=="ok" and not s.stale for s in enabled)
        total=sum(self.settings.enabled.values())
        models=sum(len(s.models) for s in enabled)
        known=sum(m.remaining_percent is not None and not m.expired() and m.kind=="quota"
                  for s in enabled if not s.stale and s.status=="ok" for m in s.metrics)
        for label,value in zip(self.stat_values,(f"{live} / {total}",str(models),str(known))):
            label.setText(value)

    def update_models(self):
        data=[]
        for key,snap in self.snapshots.items():
            if not self.settings.enabled.get(key):continue
            for row in snap.models:
                data.append((row.provider,row.model,row.status,row.note))
            if snap.active_model and not any(r.status=="active" and r.model in snap.active_model for r in snap.models):
                data.append((self.settings.names[key],snap.active_model,"selected","Quota not reported per model"))
        self.models_table.setRowCount(len(data))
        for i,row in enumerate(data):
            for j,value in enumerate(row):
                self.models_table.setItem(i,j,QTableWidgetItem(str(value)))
        self.filter_models(self.model_search.text())

    def filter_models(self,query):
        q=query.casefold()
        for i in range(self.models_table.rowCount()):
            text=" ".join(self.models_table.item(i,j).text() for j in range(4) if self.models_table.item(i,j))
            self.models_table.setRowHidden(i,q not in text.casefold())

    def show_dashboard(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def show_widget(self):
        self.compact.start_position()
        self.compact.show()
        self.compact.raise_()

    def toggle_widget(self):
        if self.compact.isVisible():
            self.compact.hide_widget()
        else:
            self.show_widget()

    def quit_app(self):
        self.closing=True
        self.timer.stop()
        self.observer_timer.stop()
        self.compact.save_layout()
        self.compact.hide()
        if self.availability_dialog:self.availability_dialog.close()
        if self.tray:self.tray.hide()
        self.close()
        QApplication.instance().quit()

    @Slot(str, object)
    def _observed(self, key, snapshot):
        if snapshot.status != "ok" and key in self.cache.rows:
            snapshot = self.cache.rows[key].as_stale(snapshot.note)
        if key=='fcc' and snapshot.status=='ok':
            snapshot=retain_fcc_catalog(snapshot,self.cache.rows.get(key))
        self.snapshots[key] = snapshot
        if key == 'fcc':
            self._fcc_base = snapshot
            self._telemetry_signature = None
            self.sync_observer(redraw=False)

    def check_limits(self):
        ru=is_ru(self.text)
        if self.demo or getattr(self,"_checking_limits",False):return
        scopes=eligible_scopes(self._fcc_base,"all")
        if not scopes or not observer_live(self.root):
            QMessageBox.information(self,"FCC","Запустите FCC с учётом квот и дождитесь каталога моделей." if ru else "Start FCC with quota observation and wait for its catalogue.")
            return
        warning=("Проверить до трёх моделей — по одной на поддерживаемого провайдера? Следующее нажатие проверит другие модели. Всего максимум 6 запросов в сутки. Проверка расходует квоту и может стоить денег." if ru else "Check up to three models, one per supported provider? Next click rotates model IDs. At most six tests daily. Tests consume quota and may incur costs.")
        if QMessageBox.question(self,"FCC",warning)!=QMessageBox.StandardButton.Yes:return
        self._checking_limits=True
        self.check_button.setEnabled(False);self.compact.check_button.setEnabled(False)
        self.compact.state.setText("Проверяем лимиты…" if ru else "Checking limits…")
        self.footer.setText("Проверяем лимиты FCC…" if ru else "Checking FCC quotas…")
        self._batch_worker=BatchProbeWorker(self.root,self.settings.fcc_port,scopes)
        self._batch_worker.signals.finished.connect(self.batch_finished)
        QThreadPool.globalInstance().start(self._batch_worker)

    def batch_finished(self,count):
        self._checking_limits=False
        self.check_button.setEnabled(True);self.compact.check_button.setEnabled(True)
        self.sync_observer()
        ru=is_ru(self.text)
        message=((f"Выполнено проверок: {count}" if ru else f"Tests completed: {count}") if count
                 else ("Дневной бюджет проверок исчерпан или источник недоступен." if ru else "Daily test budget exhausted or source unavailable."))
        self.footer.setText(message)
        self.show_availability()
        self.availability_dialog.summary.setToolTip(message)
        if count==0: QMessageBox.information(self,"FCC",message)

    def sync_observer(self, redraw=True):
        if self.demo or self._fcc_base is None or not self.settings.enabled.get('fcc'):
            return
        merged = merge_observations(self._fcc_base, self.root)
        fingerprint = (merged, tuple(m.expired() for m in merged.metrics), tuple(sorted(probe_results(self.root).items())))
        if fingerprint != self._telemetry_signature:
            self._telemetry_signature = fingerprint
            self.snapshots['fcc'] = merged
            if redraw:
                self.redraw()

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
        if hasattr(self,"compact"):self.compact.state.setText(self.text["wait"])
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
            visible=self.compact.isVisible()
            self.compact.setWindowFlag(Qt.WindowStaysOnTopHint,self.settings.always_on_top)
            if visible:self.compact.show()
            self.timer.setInterval(self.settings.refresh_seconds * 1000)
            self.update_text()
            self.redraw()
            self.refresh_now()

    def closeEvent(self,event):
        if not self.closing and hasattr(self,"compact") and self.compact.isVisible():
            self.hide();event.ignore();return
        self.timer.stop()
        if self.tray:self.tray.hide()
        if hasattr(self,"compact"):self.compact.hide()
        super().closeEvent(event)


def run(demo=False, mode="widget"):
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
    # A user-only local socket lets the other launcher open the second mode
    # without duplicating refresh workers or competing for the cache.
    server=None
    lock=None
    if not demo:
        import hashlib
        from PySide6.QtNetwork import QLocalServer,QLocalSocket
        name="QuotaDeck-"+hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:20]
        lock=QLockFile(str(root/"instance.lock"))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            client=QLocalSocket()
            client.connectToServer(name)
            if client.waitForConnected(1500):
                client.write(mode.encode("ascii"))
                client.flush()
                client.waitForBytesWritten(1000)
                client.disconnectFromServer()
            return 0
        QLocalServer.removeServer(name)
        server=QLocalServer(app)
        server.setSocketOptions(QLocalServer.UserAccessOption)
        if not server.listen(name):
            lock.unlock()
            return 1
    window = Window(root, auto_refresh=not demo, demo=demo)
    if server:
        def accept():
            while server.hasPendingConnections():
                sock=server.nextPendingConnection()
                def receive(s=sock):
                    command=bytes(s.readAll()).decode("ascii",errors="ignore")
                    if command=="window":window.show_dashboard()
                    elif command=="widget":window.show_widget()
                    elif command=="availability":window.show_availability()
                    s.disconnectFromServer()
                sock.readyRead.connect(receive)
                sock.disconnected.connect(sock.deleteLater)
                if sock.bytesAvailable():receive()
        server.newConnection.connect(accept)
    if mode in ("widget","availability"):
        window.show_widget()
        if mode=="availability":window.show_availability()
    else:
        window.show_dashboard()
    result=app.exec()
    if server:server.close()
    if lock:lock.unlock()
    return result
