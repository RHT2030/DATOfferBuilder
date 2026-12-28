"""DAT Offer Builder. Local screenshot evidence and deliberate offer review.

THESIS: A live load review pairs editable facts with their screenshot and offer.
OWN-WORLD: Kit-authored Vibrant Glass, neutral panes, one system-blue accent.
STORY: Capture, inspect evidence, correct every field, then explicitly copy.
FIRST VIEWPORT: Glass sidebar, route/schedule/rate left, source/offer right.
FORM: Supplied Vibrant Glass kit adapted to native Windows chrome and behavior.
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, and DESIGN.md
"""
from __future__ import annotations

import sys

# Dispatch before importing Qt so the OCR process is independent of the interface.
if __name__ == '__main__' and len(sys.argv) > 1:
    if sys.argv[1] == '--ocr-worker':
        from ocr_worker import main as worker_main
        raise SystemExit(worker_main(sys.argv[2:]))
    if sys.argv[1] == '--ocr-worker-daemon':
        from ocr_worker import run_daemon
        raise SystemExit(run_daemon())

from dataclasses import dataclass, field
from decimal import Decimal
import hashlib
import os
from pathlib import Path

from PySide6.QtCore import QEvent, QRect, QSize, QStringListModel, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QImage,
    QImageReader,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
    QShortcut,
    QTextBlockFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QCompleter,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core import (
    FIELD_LABELS,
    FREE_TEXT_FIELDS,
    clamp_crop,
    compute_bumped_max_rate,
    format_offer,
    miles_value,
    parse_rpm_shortcut,
    rate_value,
    sanitize_free_text,
    sanity_warnings,
    total_miles,
    validate_fields,
)
from dialogs import open_drafts_dialog, open_history_dialog
from load_parser import parse_dat_insights, parse_dat_text
from storage import (
    DEFAULT_QUICK_COMMODITIES,
    DraftStore,
    default_data_dir,
    HistoryStore,
    clear_session_state,
    is_valid_draft_id,
    load_preferences,
    load_session_state,
    sanitize_insights,
    save_preferences,
    save_session_state,
)
from ui_components import DARK, LIGHT, OCRController, ScreenshotView, apply_backdrop, icon, stylesheet

APP_NAME = 'DAT Offer Builder'
APP_VERSION = '2.4.0'
APP_AUTHOR = 'Rahmat Rezaei'
APP_ROOT = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
RESOURCE_ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
MAX_IMAGE_PIXELS = 80_000_000
UNDO_IMAGE_BUDGET = 192 * 1024 * 1024
MAX_IMAGE_FILE_BYTES = 100_000_000
_FONTS_READY = False

DEFAULT_COMMODITIES = [
    'FAK', 'Freight of All Kinds', 'General Freight', 'Dry Goods',
    'Palletized Freight', 'Machinery', 'Produce', 'Building Materials',
    'Paper Rolls', 'Auto Parts', 'Beverages', 'Unknown',
]
DAY_SUGGESTIONS = [
    'Today', 'Tomorrow', 'Monday', 'Tuesday', 'Wednesday',
    'Thursday', 'Friday', 'Saturday', 'Sunday', 'ASAP', 'Flexible', 'TBD',
]
TIME_SUGGESTIONS = [
    'FCFS', 'Ready now', 'By appointment', 'Appointment only',
    'ASAP', 'Open', 'Anytime', 'Drop & hook',
    '08:00 - 16:00', '07:00 - 15:00', '08:00 - 14:00', 'TBD',
]


def _image_digest(image: QImage | None) -> str:
    if image is None or image.isNull() or image.width() * image.height() > MAX_IMAGE_PIXELS:
        return ''
    normalized = image.convertToFormat(QImage.Format.Format_RGBA8888)
    digest = hashlib.sha256()
    digest.update(f'{normalized.width()}x{normalized.height()}:'.encode())
    digest.update(memoryview(normalized.constBits()))
    return digest.hexdigest()


@dataclass
class LoadSnapshot:
    fields: dict
    manual_keys: set
    draft_id: str | None
    image: QImage | None
    source_name: str
    capture_name: str
    capture_meta: str
    ocr_text: str
    tab: int
    selection: tuple | None
    evidence: dict
    detected: dict
    scan_image: QImage | None
    scan_origin: tuple
    retry: bool
    insights: dict = field(default_factory=dict)


def register_fonts():
    global _FONTS_READY
    if _FONTS_READY:
        return
    for name in ('Inter-Variable.ttf', 'JetBrainsMono-Variable.ttf'):
        path = RESOURCE_ROOT / 'assets' / 'fonts' / name
        if path.exists():
            QFontDatabase.addApplicationFont(str(path))
    QApplication.instance().setFont(QFont('Inter', 11))
    _FONTS_READY = True


class Backdrop(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.dark = False
        self.glass = False
        self.setObjectName('root')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        gradient = QLinearGradient(0, 0, self.width(), self.height())
        stops = (
            ('#26344e', '#495b86', '#8a7f9e', '#c7a68f')
            if self.dark
            else ('#9fb6d9', '#c6d3ea', '#e6dbe3', '#f3dcc7')
        )
        for at, hex_color in zip((0, 0.45, 0.7, 1), stops):
            color = QColor(hex_color)
            if self.glass:
                color.setAlpha(135 if self.dark else 155)
            gradient.setColorAt(at, color)
        painter.fillRect(self.rect(), gradient)
        hills = (
            ('#687ba2', '#4b6089', '#384c72', '#293b5c')
            if self.dark
            else ('#b9c8e3', '#9fb3d6', '#8399c4', '#6c83b0')
        )
        w, h = self.width(), self.height()
        for index, hex_color in enumerate(hills):
            y = h * (0.51 + index * 0.105)
            path = QPainterPath()
            path.moveTo(0, y + h * 0.07)
            path.cubicTo(w * 0.25, y - h * 0.08, w * 0.34, y + h * 0.08, w * 0.55, y - h * 0.02)
            path.cubicTo(w * 0.7, y - h * 0.08, w * 0.83, y + h * 0.05, w, y - h * 0.035)
            path.lineTo(w, h)
            path.lineTo(0, h)
            path.closeSubpath()
            color = QColor(hex_color)
            if self.glass:
                color.setAlpha(120)
            painter.fillPath(path, color)


class MainWindow(QMainWindow):
    def __init__(self, data_dir=None):
        super().__init__()
        QImageReader.setAllocationLimit(256)
        register_fonts()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icon('scan', '#007AFF', 32))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAcceptDrops(True)
        self.data_dir = Path(data_dir) if data_dir else default_data_dir(APP_ROOT)
        self.draft_store = DraftStore(self.data_dir)
        self.history_store = HistoryStore(self.data_dir)
        self.dark = False
        self.image = None
        self.source_name = 'No image loaded'
        self.manual_keys = set()
        self.updating = False
        self.busy = False
        self.scan_failed = False
        self.draft_id = None
        self.errors = {}
        self.entries = {}
        self.field_captions = {}
        self.field_groups = {}
        self.buttons = []
        self.bump_buttons = []
        self.positive_bump_buttons = []
        self.negative_bump_button = None
        self.last_scan_image = None
        self.last_scan_preserve = False
        self.scan_origin = (0, 0)
        self.evidence = {}
        self.detected = {}
        self.insights = {}
        self.load_history = []
        self.recent_commodities = []
        self.quick_commodities = list(DEFAULT_QUICK_COMMODITIES)
        self._last_revealed_field = None
        self._loading_prefs = False
        self._restoring_session = False
        self._last_watched_hash = ''
        self._pending_snip = False
        self._pending_clipboard_check = False
        self._cleared_session = None
        self._snip_timer = QTimer(self)
        self._snip_timer.setSingleShot(True)
        self._snip_timer.setInterval(60_000)
        self._snip_timer.timeout.connect(self._cancel_pending_snip)
        self._clipboard_retries = 0
        self._layout_state = None
        self._restored_geometry = None
        self._commodity_model = QStringListModel(DEFAULT_COMMODITIES, self)
        self.controller = OCRController(self, fallback_temp_dir=self.data_dir / '.tmp', persistent=True)
        self.controller.completed.connect(self.on_recognized)
        self.controller.failed.connect(self.on_scan_failed)
        self.controller.busyChanged.connect(self.set_busy)

        self._clipboard_timer = QTimer(self)
        self._clipboard_timer.setSingleShot(True)
        self._clipboard_timer.setInterval(250)
        self._clipboard_timer.timeout.connect(self._on_clipboard_changed)

        self._session_timer = QTimer(self)
        self._session_timer.setSingleShot(True)
        self._session_timer.setInterval(800)
        self._session_timer.timeout.connect(self._save_session_state)

        self._copy_feedback_timer = QTimer(self)
        self._copy_feedback_timer.setSingleShot(True)
        self._copy_feedback_timer.setInterval(1500)
        self._copy_feedback_timer.timeout.connect(self._reset_copy_button_feedback)

        self._build_ui()
        self._load_preferences()
        self.apply_theme()
        if self.restore_toggle.isChecked():
            self._restore_session()
        self.refresh_offer()
        self._shortcuts()
        QApplication.clipboard().dataChanged.connect(self._schedule_clipboard_check)
        self._apply_initial_geometry()
        if not any(self.fields().values()) and not self.ocr_text.toPlainText().strip():
            self.status('Ready. Paste a screenshot or DAT text, browse an image, or enter details manually.')

    def warm_ocr_worker(self):
        """Pre-warm the isolated OCR worker process after the window is shown."""
        self.controller.warm_up()

    @property
    def previous_load(self):
        return self.load_history[-1] if self.load_history else None

    @previous_load.setter
    def previous_load(self, value):
        if value is None:
            self.load_history.clear()
        else:
            self.load_history.append(value)
            if len(self.load_history) > 10:
                del self.load_history[:-10]

    def label(self, text='', name=None):
        obj = QLabel(text)
        obj.setTextFormat(Qt.TextFormat.PlainText)
        if name:
            obj.setObjectName(name)
        if name in ('small', 'fieldLabel'):
            obj.setWordWrap(True)
        return obj

    def button(self, text, name, callback, primary=False, compact=False):
        obj = QPushButton(text.replace('&', '&&'))
        obj.setCursor(Qt.CursorShape.PointingHandCursor)
        obj.setIconSize(QSize(18, 18))
        obj.setAccessibleName(text)
        obj.clicked.connect(callback)
        if primary:
            obj.setObjectName('primary')
        elif compact:
            obj.setObjectName('compact')
        self.buttons.append((obj, name, primary))
        return obj

    def panel(self):
        frame = QFrame()
        frame.setObjectName('panel')
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        return frame, layout

    def _build_ui(self):
        self.backdrop = Backdrop()
        self.setCentralWidget(self.backdrop)
        shell = QHBoxLayout(self.backdrop)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        self.sidebar = QWidget()
        self.sidebar.setObjectName('sidebar')
        self.sidebar.setFixedWidth(248)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(12, 18, 12, 14)
        side.setSpacing(4)
        side.addSpacing(5)
        side.addWidget(self.label(APP_NAME, 'sideLabel'))
        side.addSpacing(9)

        self.review_nav = self.button('Review', 'review', self.show_review)
        self.review_nav.setObjectName('nav')
        side.addWidget(self.review_nav)
        self.drafts_nav = self.button('Drafts', 'save', self.open_drafts)
        self.drafts_nav.setObjectName('nav')
        side.addWidget(self.drafts_nav)
        self.history_nav = self.button('History', 'history', self.open_history)
        self.history_nav.setObjectName('nav')
        side.addWidget(self.history_nav)
        self.settings_nav = self.button('Settings', 'settings', self.show_settings)
        self.settings_nav.setObjectName('nav')
        side.addWidget(self.settings_nav)
        self.about_nav = self.button('About', 'info', self.show_about)
        self.about_nav.setObjectName('nav')
        side.addWidget(self.about_nav)

        side.addSpacing(16)
        side.addWidget(self.label('Current capture', 'sideLabel'))
        self.capture_card = QFrame()
        self.capture_card.setObjectName('sideCard')
        cap = QVBoxLayout(self.capture_card)
        cap.setContentsMargins(11, 11, 11, 11)
        cap.setSpacing(5)
        self.capture_thumb = self.label('')
        self.capture_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.capture_thumb.setFixedHeight(84)
        self.capture_thumb.setObjectName('captureThumb')
        self.capture_thumb.setText('No screenshot yet')
        cap.addWidget(self.capture_thumb)
        self.capture_name = self.label('No image loaded')
        self.capture_name.setWordWrap(True)
        cap.addWidget(self.capture_name)
        self.capture_meta = self.label('Paste or browse an image', 'small')
        cap.addWidget(self.capture_meta)
        side.addWidget(self.capture_card)
        side.addStretch()

        ocr_card = QFrame()
        ocr_card.setObjectName('sideCard')
        oc = QHBoxLayout(ocr_card)
        oc.setContentsMargins(10, 9, 10, 9)
        oc.setSpacing(8)
        self.offline = self.label('●')
        self.offline.setFixedWidth(14)
        oc.addWidget(self.offline)
        ocr_text = QVBoxLayout()
        ocr_text.setSpacing(1)
        offline_title = self.label('Local OCR · Offline')
        offline_title.setWordWrap(True)
        ocr_text.addWidget(offline_title)
        ocr_text.addWidget(self.label('Nothing leaves this PC', 'small'))
        oc.addLayout(ocr_text, 1)
        side.addWidget(ocr_card)
        shell.addWidget(self.sidebar)

        self.pane = QWidget()
        self.pane.setObjectName('pane')
        pane = QVBoxLayout(self.pane)
        pane.setContentsMargins(26, 12, 20, 16)
        pane.setSpacing(8)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        titlebox = QVBoxLayout()
        titlebox.setSpacing(0)
        titlebox.addWidget(self.label('Review Load', 'title'))
        self.theme_name = self.label('Check the parsed fields, then copy the offer', 'small')
        titlebox.addWidget(self.theme_name)
        toolbar.addLayout(titlebox)
        toolbar.addStretch()

        tools = QFrame()
        tools.setObjectName('toolbarGroup')
        tl = QHBoxLayout(tools)
        tl.setContentsMargins(1, 0, 1, 0)
        tl.setSpacing(0)
        self.paste_button = self.button('Paste screenshot', 'paste', self.paste_image)
        self.paste_button.setObjectName('toolbar')
        self.browse_button = self.button('Browse image', 'image', self.browse_image)
        self.browse_button.setObjectName('toolbar')
        self.rescan_button = self.button('Rescan selection', 'scan', lambda: self.scan_selection(True))
        self.rescan_button.setObjectName('toolbar')
        self.rescan_button.setEnabled(False)
        self.snip_button = self.button('Snip screen', 'snip', self.snip_screen)
        self.snip_button.setObjectName('toolbar')
        self.snip_button.setToolTip('Open Windows Snipping Tool and auto-scan the captured snip')
        self.watch_button = self.button(
            'Auto-watch', 'eye', lambda: self.set_clipboard_watch(self.watch_button.isChecked())
        )
        self.watch_button.setCheckable(True)
        self.watch_button.setObjectName('toolbar')
        self.watch_button.setToolTip('Auto-capture new screenshots copied to the clipboard')
        for b in (self.paste_button, self.browse_button, self.rescan_button, self.snip_button, self.watch_button):
            tl.addWidget(b)
        toolbar.addWidget(tools)

        self.pin_button = self.button('', 'pin', lambda: self.set_always_on_top(self.pin_button.isChecked()))
        self.pin_button.setCheckable(True)
        self.pin_button.setObjectName('theme')
        self.pin_button.setToolTip('Keep window pinned on top')
        self.pin_button.setAccessibleName('Keep window pinned on top')
        toolbar.addWidget(self.pin_button)

        self.theme_button = self.button('', 'moon', self.toggle_theme)
        self.theme_button.setObjectName('theme')
        toolbar.addWidget(self.theme_button)
        pane.addLayout(toolbar)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedHeight(3)
        self.progress.hide()
        pane.addWidget(self.progress)

        self.pages = QTabWidget()
        self.pages.tabBar().hide()
        self.pages.setDocumentMode(True)
        pane.addWidget(self.pages, 1)

        review = QWidget()
        review_layout = QVBoxLayout(review)
        review_layout.setContentsMargins(0, 0, 0, 0)
        review_layout.setSpacing(6)
        self.workspace_scroll = QScrollArea()
        self.workspace_scroll.setWidgetResizable(True)
        workspace = QWidget()
        columns = QHBoxLayout(workspace)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(18)
        self.columns = columns
        self.left_col = QWidget()
        left = QVBoxLayout(self.left_col)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(12)
        self.right_col = QWidget()
        right = QVBoxLayout(self.right_col)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(12)
        self.right_col.setFixedWidth(500)
        self._build_fields(left)
        self._build_source(right)
        self._build_offer(right)
        columns.addWidget(self.left_col, 1)
        columns.addWidget(self.right_col, 0)
        self.workspace_scroll.setWidget(workspace)
        review_layout.addWidget(self.workspace_scroll, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        footer.addWidget(self.action_footer)
        review_layout.addLayout(footer)
        self.pages.addTab(review, 'Review')
        self._build_settings()
        self._build_about()

        statusbar = QHBoxLayout()
        statusbar.setSpacing(8)
        self.status_label = self.label('', 'small')
        self.status_label.setWordWrap(True)
        statusbar.addWidget(self.status_label, 1)
        self.source_jump = self.button(
            'View source', 'image', lambda: self.workspace_scroll.ensureWidgetVisible(self.view), compact=True
        )
        self.source_jump.hide()
        statusbar.addWidget(self.source_jump)
        self.cancel_button = self.button('Cancel scan', 'close', lambda: self.controller.cancel(), compact=True)
        self.cancel_button.hide()
        statusbar.addWidget(self.cancel_button)
        self.retry_button = self.button('Retry scan', 'reset', self.retry_scan, compact=True)
        self.retry_button.hide()
        statusbar.addWidget(self.retry_button)
        self.undo_button = self.button('Undo last load change', 'reset', self.undo_load, compact=True)
        self.undo_button.setText('Undo')
        self.undo_button.setToolTip('Restore the load before the last scan or replacement (Ctrl+Shift+Z)')
        self.undo_button.setEnabled(False)
        statusbar.addWidget(self.undo_button)
        self.crop_new_button = self.button(
            'New load from crop', 'plus', lambda: self.scan_selection(False), compact=True
        )
        self.crop_new_button.setEnabled(False)
        statusbar.addWidget(self.crop_new_button)
        statusbar.addWidget(self.button('New load', 'plus', self.new_load, compact=True))
        pane.addLayout(statusbar)
        shell.addWidget(self.pane, 1)
        self.show_review()

    def _build_source(self, right):
        frame, layout = self.panel()
        frame.setMinimumHeight(336)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.source_tabs = QTabWidget()
        self.source_tabs.setDocumentMode(True)
        self.source_tabs.tabBar().setDrawBase(False)
        self.source_tabs.setAccessibleName('Source screenshot or OCR text')
        head.addWidget(self.label('Source', 'panelTitle'))
        head.addStretch()
        self.source_hint = self.label('Drag to select one load', 'small')
        self.source_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.source_hint.setWordWrap(False)
        head.addWidget(self.source_hint)
        layout.addLayout(head)

        self.source_label = self.label(self.source_name, 'small')
        self.source_label.setWordWrap(True)
        self.source_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        image_page = QWidget()
        il = QVBoxLayout(image_page)
        il.setContentsMargins(0, 4, 0, 0)
        il.setSpacing(5)
        self.view = ScreenshotView()
        self.view.selectionChanged.connect(self.update_selection)
        self.view.setFixedHeight(250)
        il.addWidget(self.view)
        zoom = QHBoxLayout()
        zoom.setSpacing(4)
        zoom.addWidget(self.source_label, 1)
        zoom.addWidget(self.button('Fit', 'fit', self.view.fit_image, compact=True))
        zoom.addWidget(self.button('−', 'minus', lambda: self.view.zoom(1 / 1.25), compact=True))
        zoom.addWidget(self.button('+', 'plus', lambda: self.view.zoom(1.25), compact=True))
        il.addLayout(zoom)
        self.source_tabs.addTab(image_page, 'Source screenshot')

        text_page = QWidget()
        tl = QVBoxLayout(text_page)
        tl.setContentsMargins(0, 4, 0, 0)
        self.ocr_text = QPlainTextEdit()
        self.ocr_text.setPlaceholderText('Recognized text appears here. You can also paste source text.')
        self.ocr_text.setAccessibleName('Recognized or pasted source text')
        self.ocr_text.textChanged.connect(self._on_ocr_text_changed)
        tl.addWidget(self.ocr_text, 1)
        self.extract_button = self.button('Extract text as new load', 'scan', self.extract_text, compact=True)
        tl.addWidget(self.extract_button)
        self.source_tabs.addTab(text_page, 'OCR text')
        self.source_tabs.setFixedHeight(326)
        layout.addWidget(self.source_tabs)
        right.addWidget(frame)

    def add_field(self, parent, key, label, placeholder, row, col, span=1):
        group = QWidget()
        vl = QVBoxLayout(group)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(5)
        caption = self.label(label, 'fieldLabel')
        entry = QLineEdit()
        entry.setPlaceholderText(placeholder)
        entry.setAccessibleName(label)
        entry.setProperty('sourceField', key)
        entry.setMaxLength(240 if key in FREE_TEXT_FIELDS else 160)
        entry.setMinimumWidth(65)
        caption.setBuddy(entry)
        self.field_captions[key] = caption
        self.field_groups[key] = group
        entry.textEdited.connect(lambda _text, k=key: self.field_edited(k))
        self._attach_completer(entry, key)
        self.entries[key] = entry
        vl.addWidget(caption)
        vl.addWidget(entry)
        parent.addWidget(group, row, col, 1, span)
        return entry

    def _attach_completer(self, entry, key):
        if key == 'commodity':
            completer = QCompleter(self._commodity_model, entry)
        elif key in ('pu_day', 'del_day'):
            completer = QCompleter(DAY_SUGGESTIONS, entry)
        elif key in ('pu_time', 'del_time'):
            completer = QCompleter(TIME_SUGGESTIONS, entry)
        else:
            return
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        completer.activated.connect(lambda _text, k=key: QTimer.singleShot(0, lambda: self.field_edited(k)))
        entry.setCompleter(completer)

    def _build_fields(self, left):
        hero, layout = self.panel()
        hero.setObjectName('hero')
        route_head = QHBoxLayout()
        route_head.setSpacing(8)
        self.route_title = self.label('Add pickup and delivery', 'routeTitle')
        self.route_title.setWordWrap(True)
        route_head.addWidget(self.route_title, 1)
        self.swap_button = self.button('', 'swap', self.swap_locations, compact=True)
        self.swap_button.setAccessibleName('Swap pickup and delivery')
        self.swap_button.setToolTip('Swap pickup and delivery cities')
        route_head.addWidget(self.swap_button)
        layout.addLayout(route_head)

        route = QGridLayout()
        route.setHorizontalSpacing(12)
        route.setColumnStretch(0, 1)
        route.setColumnStretch(1, 1)
        self.add_field(route, 'pu_location', 'Pickup city and state', 'City, ST', 0, 0)
        self.add_field(route, 'del_location', 'Delivery city and state', 'City, ST', 0, 1)
        ref = self.add_field(route, 'reference_id', 'DAT reference ID', 'Optional', 1, 0)
        ref.editingFinished.connect(self.update_duplicate_notice)
        self.duplicate_button = self.button(
            'View matching drafts', 'save', lambda: self.open_drafts(reference=self.fields()['reference_id']), compact=True
        )
        self.duplicate_button.hide()
        route.addWidget(self.duplicate_button, 1, 1)
        layout.addLayout(route)

        chips = QGridLayout()
        self.chips_layout = chips
        chips.setHorizontalSpacing(7)
        chips.setVerticalSpacing(6)
        self.all_in_chip = self.label('— all-in', 'accentChip')
        chips.addWidget(self.all_in_chip, 0, 0)
        self.loaded_chip = self.label('— loaded', 'chip')
        chips.addWidget(self.loaded_chip, 0, 1)
        self.total_chip = self.label('— total', 'chip')
        chips.addWidget(self.total_chip, 0, 2)
        chips.setColumnStretch(3, 1)
        layout.addLayout(chips)

        self.mileage_bar = QProgressBar()
        self.mileage_bar.setRange(0, 1000)
        self.mileage_bar.setValue(0)
        self.mileage_bar.setTextVisible(False)
        self.mileage_bar.setFixedHeight(6)
        layout.addWidget(self.mileage_bar)

        mileage = QHBoxLayout()
        self.deadhead_label = self.label('Deadhead —', 'small')
        self.loaded_label = self.label('Loaded —', 'small')
        mileage.addWidget(self.deadhead_label)
        mileage.addStretch()
        mileage.addWidget(self.loaded_label)
        layout.addLayout(mileage)
        left.addWidget(hero)

        schedule, sv = self.panel()
        sv.addWidget(self.label('Schedule', 'panelTitle'))
        grid = QGridLayout()
        self.schedule_grid = grid
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        for i in range(4):
            grid.setColumnStretch(i, 1)
        self.add_field(grid, 'pu_day', 'Pickup date / day', 'Today, 11/18, or ASAP', 0, 0)
        self.add_field(grid, 'pu_time', 'Pickup time', '8AM-2PM, FCFS, or any note', 0, 1)
        self.add_field(grid, 'del_day', 'Delivery date / day', 'Tomorrow, 11/19, or ASAP', 0, 2)
        self.add_field(grid, 'del_time', 'Delivery time', '8AM, FCFS, or any note', 0, 3)
        sv.addLayout(grid)
        left.addWidget(schedule)

        self.insights_frame, iv = self.panel()
        iv.setSpacing(6)
        ihead = QHBoxLayout()
        ihead.setSpacing(8)
        ihead.addWidget(self.label('DAT insights', 'panelTitle'))
        self.equip_chip = self.label('', 'infoChip')
        self.equip_chip.hide()
        ihead.addWidget(self.equip_chip)
        ihead.addStretch()
        iv.addLayout(ihead)
        self.insights_chips = QGridLayout()
        self.insights_chips.setHorizontalSpacing(6)
        self.insights_chips.setVerticalSpacing(5)
        iv.addLayout(self.insights_chips)
        self.insights_comments = self.label('', 'small')
        self.insights_comments.setWordWrap(True)
        self.insights_comments.hide()
        iv.addWidget(self.insights_comments)
        self.insights_frame.hide()
        left.addWidget(self.insights_frame)

        rate, rv = self.panel()
        rate.setMinimumHeight(300)
        ratehead = QHBoxLayout()
        ratehead.addWidget(self.label('Load & rate', 'panelTitle'))
        ratehead.addStretch()
        self.metrics_label = self.label('Per-mile rates appear after rate and miles are entered', 'small')
        self.metrics_label.setWordWrap(True)
        self.metrics_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        ratehead.addWidget(self.metrics_label, 1)
        rv.addLayout(ratehead)

        rgrid = QGridLayout()
        rgrid.setHorizontalSpacing(12)
        rgrid.setVerticalSpacing(12)
        for i in range(3):
            rgrid.setColumnStretch(i, 1)
        self.add_field(rgrid, 'weight', 'Weight · lb', 'Enter weight', 0, 0)
        self.add_field(rgrid, 'deadhead', 'Deadhead · mi', 'Enter miles', 0, 1)
        self.add_field(rgrid, 'miles', 'Loaded miles · mi', 'Enter miles', 0, 2)
        self.add_field(rgrid, 'rate', 'Rate · USD', 'Enter rate', 1, 0)
        self.max_rate_entry = self.add_field(rgrid, 'max_rate', 'Max rate · USD', 'Enter max rate or @2.50', 1, 1, 2)
        self.max_rate_entry.returnPressed.connect(self._apply_max_rate_shortcut)
        self.max_rate_entry.editingFinished.connect(self._apply_max_rate_shortcut)

        bump_row = QHBoxLayout()
        bump_row.setContentsMargins(0, 2, 0, 0)
        bump_row.setSpacing(6)
        neg_btn = self.button('-$100', 'minus', lambda _=False: self._bump_max_rate(-100, 0))
        neg_btn.setObjectName('chipBtn')
        neg_btn.setToolTip('Subtract $100 from current Max rate')
        neg_btn.setEnabled(False)
        bump_row.addWidget(neg_btn)
        self.negative_bump_button = neg_btn
        self.bump_buttons.append(neg_btn)

        for label_txt, delta_amt, pct in (('+$100', 100, 0), ('+$200', 200, 0), ('+10%', 0, 10)):
            b = self.button(label_txt, 'plus', lambda _=False, d=delta_amt, p=pct: self._bump_max_rate(d, p))
            b.setObjectName('chipBtn')
            b.setToolTip(f'Add {label_txt} to Max rate (stacks on each click)')
            b.setEnabled(False)
            bump_row.addWidget(b)
            self.positive_bump_buttons.append(b)
            self.bump_buttons.append(b)

        self.reset_max_button = self.button('= Rate', 'reset', self._reset_max_rate_to_rate)
        self.reset_max_button.setObjectName('chipBtn')
        self.reset_max_button.setToolTip('Reset Max rate back to posted Rate')
        self.reset_max_button.hide()
        bump_row.addWidget(self.reset_max_button)
        bump_row.addStretch()
        self.field_groups['max_rate'].layout().addLayout(bump_row)

        self.add_field(rgrid, 'commodity', 'Commodity', 'Enter any commodity', 2, 0, 3)
        self.commodity_chip_layout = QGridLayout()
        self.commodity_chip_layout.setContentsMargins(0, 2, 0, 0)
        self.commodity_chip_layout.setHorizontalSpacing(6)
        self.commodity_chip_layout.setVerticalSpacing(5)
        self.commodity_chip_buttons = []
        self.field_groups['commodity'].layout().addLayout(self.commodity_chip_layout)
        self._rebuild_commodity_chips()

        rv.addLayout(rgrid)
        rv.addStretch()
        self.explicit_copy = self.label('Copy only after Review & copy', 'small')
        rv.addWidget(self.explicit_copy)
        left.addWidget(rate, 1)

    def _rebuild_commodity_chips(self):
        while self.commodity_chip_layout.count():
            item = self.commodity_chip_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                self.buttons = [(b, n, p) for b, n, p in self.buttons if b is not widget]
                widget.deleteLater()
        self.commodity_chip_buttons = []
        chips = self.quick_commodities[:6] or list(DEFAULT_QUICK_COMMODITIES)
        for idx, chip_val in enumerate(chips):
            cb = self.button(chip_val, 'review', lambda _=False, v=chip_val: self._set_commodity_quick(v))
            cb.setObjectName('chipBtn')
            cb.setToolTip(f'Fill Commodity with "{chip_val}"')
            self.commodity_chip_layout.addWidget(cb, 0, idx)
            self.commodity_chip_buttons.append(cb)
        self.commodity_chip_layout.setColumnStretch(len(chips), 1)

    def _build_offer(self, right):
        frame, layout = self.panel()
        frame.setMinimumHeight(255)
        head = QHBoxLayout()
        head.addWidget(self.label('Offer preview', 'panelTitle'))
        head.addStretch()
        self.draft_badge = self.label('Draft', 'badge')
        head.addWidget(self.draft_badge)
        layout.addLayout(head)
        self.offer = QPlainTextEdit()
        self.offer.setReadOnly(True)
        self.offer.setAccessibleName('Current load offer preview')
        self.offer.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.offer.setObjectName('offerText')
        layout.addWidget(self.offer, 1)
        self.review_label = self.label('', 'warning')
        self.review_label.setWordWrap(True)
        layout.addWidget(self.review_label)
        self.sanity_label = self.label('', 'warning')
        self.sanity_label.setWordWrap(True)
        self.sanity_label.hide()
        layout.addWidget(self.sanity_label)
        right.addWidget(frame, 1)

        self.action_footer = QWidget()
        self.action_footer.setMaximumWidth(500)
        actions = QHBoxLayout(self.action_footer)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(10)
        self.save_button = self.button('Save draft', 'save', self.save_draft)
        self.save_button.setMinimumHeight(40)
        self.copy_button = self.button('Review & copy', 'copy', self.review_and_copy, primary=True)
        actions.addWidget(self.save_button, 2)
        actions.addWidget(self.copy_button, 3)

    def _build_settings(self):
        settings = QWidget()
        wrap = QVBoxLayout(settings)
        wrap.setContentsMargins(0, 8, 0, 0)
        wrap.setSpacing(12)
        card, lay = self.panel()
        lay.addWidget(self.label('Appearance', 'panelTitle'))
        self.glass_toggle = QCheckBox('Windows frosted glass')
        self.glass_toggle.setChecked(True)
        self.glass_toggle.setToolTip('Use Windows acrylic where supported. Text and cards stay readable.')
        self.glass_toggle.toggled.connect(self.glass_settings_changed)
        lay.addWidget(self.glass_toggle)
        lay.addWidget(self.label('Transparency follows Windows settings and high contrast preferences.', 'small'))

        lay.addSpacing(10)
        lay.addWidget(self.label('Text', 'panelTitle'))
        text_row = QHBoxLayout()
        size_label = self.label('Text size')
        text_row.addWidget(size_label)
        self.font_size = QSpinBox()
        self.font_size.setRange(12, 20)
        self.font_size.setValue(14)
        self.font_size.setSuffix(' px')
        self.font_size.setAccessibleName('Overall text size')
        self.font_size.setMinimumWidth(115)
        size_label.setBuddy(self.font_size)
        self.font_size.setToolTip('Changes text throughout the app. Default: 14 px.')
        text_row.addWidget(self.font_size)
        text_row.addWidget(self.button('Smaller', 'minus', self.font_size.stepDown, compact=True))
        text_row.addWidget(self.button('Larger', 'plus', self.font_size.stepUp, compact=True))
        text_row.addStretch()
        lay.addLayout(text_row)
        lay.addWidget(self.label('Applies to labels, fields, buttons, menus and the offer preview. Default: 14 px.', 'small'))
        self.bold_regular = QCheckBox('Make regular text bolder')
        self.bold_regular.setAccessibleName('Make regular text bolder')
        lay.addWidget(self.bold_regular)
        lay.addWidget(self.label('Existing bold headings and emphasized text keep their weight.', 'small'))

        lay.addSpacing(10)
        lay.addWidget(self.label('Automation & offer', 'panelTitle'))
        self.watch_settings_toggle = QCheckBox('Auto-capture new screenshots from clipboard')
        self.watch_settings_toggle.setToolTip(
            'When enabled, new screenshots copied to your clipboard scan automatically without pressing Ctrl+V.'
        )
        self.watch_settings_toggle.toggled.connect(self.set_clipboard_watch)
        lay.addWidget(self.watch_settings_toggle)

        self.restore_toggle = QCheckBox('Restore last working load on startup')
        self.restore_toggle.setChecked(True)
        self.restore_toggle.setToolTip('Reopen your last unsaved fields and OCR text next time you start DAT Offer Builder.')
        self.restore_toggle.toggled.connect(self.restore_settings_changed)
        lay.addWidget(self.restore_toggle)

        self.include_ref_toggle = QCheckBox('Include Reference ID line in copied offer')
        self.include_ref_toggle.setChecked(False)
        self.include_ref_toggle.setToolTip('Append Reference ID at the bottom of the copied offer when present.')
        self.include_ref_toggle.toggled.connect(self.offer_settings_changed)
        lay.addWidget(self.include_ref_toggle)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(8)
        quick_lbl = self.label('Quick commodity chips')
        quick_row.addWidget(quick_lbl)
        self.quick_commodities_edit = QLineEdit(', '.join(self.quick_commodities))
        self.quick_commodities_edit.setPlaceholderText('FAK, Freight of All Kinds, General Freight, Unknown')
        self.quick_commodities_edit.setAccessibleName('Quick commodity chips')
        quick_lbl.setBuddy(self.quick_commodities_edit)
        self.quick_commodities_edit.editingFinished.connect(self._quick_commodities_changed)
        quick_row.addWidget(self.quick_commodities_edit, 1)
        quick_row.addWidget(self.button('Reset', 'reset', self._reset_quick_commodities, compact=True))
        lay.addLayout(quick_row)

        clear_row = QHBoxLayout()
        self.clear_local_data_button = self.button(
            'Clear local session & copy history', 'trash', self._clear_local_session_and_history, compact=True
        )
        clear_row.addWidget(self.clear_local_data_button)
        clear_row.addStretch()
        lay.addLayout(clear_row)

        self.font_size.valueChanged.connect(self.text_settings_changed)
        self.bold_regular.toggled.connect(self.text_settings_changed)
        wrap.addWidget(card)
        wrap.addStretch()
        settings_scroll = QScrollArea()
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setWidget(settings)
        self.pages.addTab(settings_scroll, 'Settings')

    def _build_about(self):
        about = QWidget()
        wrap = QVBoxLayout(about)
        wrap.setContentsMargins(0, 8, 0, 0)
        wrap.setSpacing(12)
        card, lay = self.panel()
        head = QHBoxLayout()
        head.setSpacing(12)
        self.about_icon = self.label('')
        self.about_icon.setFixedSize(40, 40)
        self.about_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.addWidget(self.about_icon)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_col.addWidget(self.label(APP_NAME, 'routeTitle'))
        self.about_creator = self.label(f'Created by {APP_AUTHOR}', 'title')
        title_col.addWidget(self.about_creator)
        head.addLayout(title_col, 1)
        head.addWidget(self.label(f'Version {APP_VERSION}', 'accentChip'))
        lay.addLayout(head)
        lay.addSpacing(6)
        desc = self.label(
            'Turn DAT load screenshots or copied load text into reviewed, ready-to-copy load offers locally on your PC.',
            'small',
        )
        desc.setWordWrap(True)
        lay.addWidget(desc)
        lay.addSpacing(8)
        details = QGridLayout()
        details.setHorizontalSpacing(18)
        details.setVerticalSpacing(8)
        for row, (k, v) in enumerate(
            (
                ('Creator', APP_AUTHOR),
                ('Version', APP_VERSION),
                ('Privacy', '100% local & offline (Windows built-in OCR)'),
                (
                    'Shortcuts',
                    'Ctrl+V Paste · Ctrl+O Open · Ctrl+Enter Copy · Ctrl+S Save draft · '
                    'Ctrl+N New · Ctrl+Shift+Z Undo · Ctrl+R Rescan · Ctrl+D Drafts · Ctrl+H History · Esc Cancel',
                ),
            )
        ):
            details.addWidget(self.label(k, 'panelTitle'), row, 0)
            val = self.label(v)
            val.setWordWrap(True)
            details.addWidget(val, row, 1)
        details.setColumnStretch(1, 1)
        lay.addLayout(details)
        wrap.addWidget(card)
        wrap.addStretch()
        about_scroll = QScrollArea()
        about_scroll.setWidgetResizable(True)
        about_scroll.setWidget(about)
        self.pages.addTab(about_scroll, 'About')

    def _quick_commodities_changed(self):
        raw = self.quick_commodities_edit.text()
        parsed = []
        seen = set()
        for part in raw.split(','):
            cleaned = sanitize_free_text(part)
            if cleaned and len(cleaned) <= 40 and cleaned.casefold() not in seen:
                seen.add(cleaned.casefold())
                parsed.append(cleaned)
            if len(parsed) >= 6:
                break
        if not parsed:
            parsed = list(DEFAULT_QUICK_COMMODITIES)
        self.quick_commodities = parsed
        self.quick_commodities_edit.setText(', '.join(self.quick_commodities))
        self._rebuild_commodity_chips()
        self.apply_theme()
        if not self._loading_prefs:
            self._save_preferences()
            self.status('Quick commodity chips updated.')

    def _reset_quick_commodities(self):
        self.quick_commodities = list(DEFAULT_QUICK_COMMODITIES)
        self.quick_commodities_edit.setText(', '.join(self.quick_commodities))
        self._rebuild_commodity_chips()
        self.apply_theme()
        if not self._loading_prefs:
            self._save_preferences()
            self.status('Quick commodity chips reset to defaults.')

    def _clear_local_session_and_history(self):
        answer = QMessageBox.question(
            self,
            'Clear session & history?',
            'Clear saved copy history and working session restore state? Saved drafts are kept.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._session_timer.stop()
        self._cleared_session = self._session_signature()
        session_ok = clear_session_state(self.data_dir)
        history_ok = self.history_store.clear()
        if not (session_ok and history_ok):
            self.status('Some local records could not be cleared. Check folder permissions and try again.')
            return
        self.status('History and session cleared. The current load will stay unsaved until edited.')

    def glass_settings_changed(self, *_):
        self.apply_theme()
        if not self._loading_prefs:
            self._save_preferences()

    def restore_settings_changed(self, *_):
        if not self._loading_prefs:
            self._save_preferences()
            self._save_session_state()

    def offer_settings_changed(self, *_):
        self.refresh_offer()
        if not self._loading_prefs:
            self._save_preferences()

    def text_settings_changed(self, *_):
        self.apply_theme()
        if self._loading_prefs:
            return
        if self._save_preferences():
            self.status('Text settings saved. Changes apply throughout the app.')
        else:
            self.status('Text updated, but preferences could not be saved to this app folder.')

    def show_review(self):
        self.pages.setCurrentIndex(0)
        self._select_nav(self.review_nav)
        self.workspace_scroll.setFocus()

    def show_settings(self):
        self.pages.setCurrentIndex(1)
        self._select_nav(self.settings_nav)

    def show_about(self):
        self.pages.setCurrentIndex(2)
        self._select_nav(self.about_nav)

    def _select_nav(self, selected):
        for button in (self.review_nav, self.drafts_nav, self.history_nav, self.settings_nav, self.about_nav):
            value = 'true' if button is selected else 'false'
            if button.property('selected') != value:
                button.setProperty('selected', value)
                button.style().unpolish(button)
                button.style().polish(button)

    def set_theme(self, dark):
        self.dark = bool(dark)
        self.apply_theme()
        if not self._loading_prefs:
            self._save_preferences()

    def set_always_on_top(self, enabled):
        enabled = bool(enabled)
        self.pin_button.blockSignals(True)
        self.pin_button.setChecked(enabled)
        self.pin_button.blockSignals(False)
        val = 'true' if enabled else 'false'
        if self.pin_button.property('selected') != val:
            self.pin_button.setProperty('selected', val)
            self.pin_button.style().unpolish(self.pin_button)
            self.pin_button.style().polish(self.pin_button)
        tip = 'Window pinned on top (click to unpin)' if enabled else 'Keep window pinned on top'
        self.pin_button.setToolTip(tip)
        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        if was_visible:
            self.show()
            self._apply_window_backdrop()
        if not self._loading_prefs:
            self._save_preferences()
            self.status('Window pinned on top.' if enabled else 'Window unpinned.')

    def set_clipboard_watch(self, enabled):
        enabled = bool(enabled)
        for ctrl in (self.watch_button, self.watch_settings_toggle):
            ctrl.blockSignals(True)
            ctrl.setChecked(enabled)
            ctrl.blockSignals(False)
        target_name = 'watchOn' if enabled else 'toolbar'
        if self.watch_button.objectName() != target_name:
            self.watch_button.setObjectName(target_name)
            self.watch_button.style().unpolish(self.watch_button)
            self.watch_button.style().polish(self.watch_button)
        if enabled and not self._loading_prefs:
            img, _ = self._clipboard_image()
            self._last_watched_hash = _image_digest(img) if img is not None else ''
        if not self._loading_prefs:
            self._save_preferences()
            self.status(
                'Auto-watch enabled. New clipboard screenshots will scan automatically.'
                if enabled
                else 'Auto-watch disabled.'
            )

    def _shortcuts(self):
        for seq, handler in (
            ('Ctrl+Return', self.review_and_copy),
            ('Ctrl+Enter', self.review_and_copy),
            ('Ctrl+O', self.browse_image),
            ('Ctrl+S', self.save_draft),
            ('Ctrl+N', self.new_load),
            ('Ctrl+Shift+Z', self.undo_load),
            ('Ctrl+R', lambda: self.scan_selection(True)),
            ('Ctrl+D', self.open_drafts),
            ('Ctrl+H', self.open_history),
            ('Escape', lambda: self.controller.cancel() if self.busy else self._cancel_pending_snip()),
        ):
            shortcut = QShortcut(QKeySequence(seq), self)
            shortcut.activated.connect(handler)
        # The event filter preserves normal text paste inside input fields.
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, obj, event):
        if isinstance(obj, QLineEdit) and event.type() in (QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress):
            key = obj.property('sourceField')
            if key and self.entries.get(key) is obj:
                if event.type() == QEvent.Type.FocusIn or key != self._last_revealed_field:
                    self.reveal_source(key)
        if (
            event.type() == QEvent.Type.KeyPress
            and event.matches(QKeySequence.StandardKey.Paste)
            and self.isActiveWindow()
            and self.pages.currentIndex() == 0
        ):
            focus = QApplication.focusWidget()
            if isinstance(focus, QSpinBox) or (isinstance(focus, (QLineEdit, QPlainTextEdit)) and not focus.isReadOnly()):
                return super().eventFilter(obj, event)
            self.paste_image()
            return True
        return super().eventFilter(obj, event)

    def reveal_source(self, key):
        if self.updating or not hasattr(self, 'source_jump'):
            return
        self._last_revealed_field = key
        self.source_jump.hide()
        if self.image is None:
            self.view.clear_source_highlight()
            self.source_label.setText(self.source_name)
            return
        label = self.entries[key].accessibleName()
        rectangles = self.evidence.get(key, [])
        if rectangles:
            self.source_tabs.setCurrentIndex(0)
            if self.view.show_source_highlight(rectangles):
                self.source_label.setText(f'{self.source_name} · {label}')
                original = self.detected.get(key, '')
                self.status(f'{label} · Screenshot read “{original}”.')
                viewport = self.workspace_scroll.viewport()
                self.source_jump.setVisible(
                    not viewport.rect().contains(self.view.mapTo(viewport, self.view.rect().center()))
                )
                return
        self.view.clear_source_highlight()
        self.source_label.setText(self.source_name)
        self.status(f'No verified screenshot highlight for {label}.')

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._apply_window_backdrop)
        QTimer.singleShot(0, self.view.fit_image)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_layout()

    def _apply_initial_geometry(self):
        available = QApplication.primaryScreen().availableGeometry()
        self.setMinimumSize(980, 620)
        geom = self._restored_geometry
        if isinstance(geom, dict):
            try:
                rect = QRect(int(geom['x']), int(geom['y']), int(geom['width']), int(geom['height']))
                if rect.width() >= 980 and rect.height() >= 620 and any(
                    screen.availableGeometry().intersects(rect) for screen in QApplication.screens()
                ):
                    self.setGeometry(rect)
                    if geom.get('maximized'):
                        self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)
                    return
            except (KeyError, TypeError, ValueError, OverflowError):
                pass
        self.resize(min(1340, available.width() - 36), min(860, available.height() - 56))

    def _update_layout(self):
        if not hasattr(self, 'right_col'):
            return
        width = self.width()
        delta = max(0, self.font_size.value() - 14)
        stacked = width < 980 + delta * 60
        compact = width < 1260 + delta * 45

        if stacked:
            self.right_col.setMinimumWidth(0)
            self.right_col.setMaximumWidth(16777215)
            self.action_footer.setFixedWidth(500)
        else:
            self.right_col.setFixedWidth(max(350 + delta * 20, min(500, int(350 + (width - 980) * 0.4))))
            self.action_footer.setFixedWidth(self.right_col.width())

        state = (stacked, compact, delta)
        if state == self._layout_state:
            return
        self._layout_state = state

        self.columns.setDirection(QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight)
        self.source_tabs.setFixedHeight(326 + delta * 12)
        self.source_hint.setText('Drag to select' if compact else 'Drag to select one load')
        for button, full, short in (
            (self.paste_button, 'Paste screenshot', 'Paste'),
            (self.browse_button, 'Browse image', 'Browse'),
            (self.rescan_button, 'Rescan selection', 'Rescan'),
            (self.snip_button, 'Snip screen', 'Snip'),
            (self.watch_button, 'Auto-watch', 'Watch'),
        ):
            button.setText(short if compact else full)

        arrangement = (
            (('pu_day', 0, 0), ('pu_time', 0, 1), ('del_day', 1, 0), ('del_time', 1, 1))
            if compact
            else (('pu_day', 0, 0), ('pu_time', 0, 1), ('del_day', 0, 2), ('del_time', 0, 3))
        )
        self.schedule_grid.setColumnStretch(2, 0 if compact else 1)
        self.schedule_grid.setColumnStretch(3, 0 if compact else 1)
        self.schedule_grid.setColumnStretch(0, 1)
        self.schedule_grid.setColumnStretch(1, 1)
        for key, row, col in arrangement:
            group = self.field_groups[key]
            self.schedule_grid.removeWidget(group)
            self.schedule_grid.addWidget(group, row, col)
        self.chips_layout.removeWidget(self.total_chip)
        if compact:
            self.chips_layout.addWidget(self.total_chip, 1, 0, 1, 2)
        else:
            self.chips_layout.addWidget(self.total_chip, 0, 2)
        self.chips_layout.setColumnStretch(2, 0)

    def toggle_theme(self):
        self.set_theme(not self.dark)

    def _apply_window_backdrop(self):
        self.backdrop.glass = apply_backdrop(self, self.dark, self.glass_toggle.isChecked()) if self.isVisible() else False
        self.glass_toggle.setToolTip(
            'Windows frosted glass active.'
            if self.backdrop.glass
            else 'Glass uses a solid fallback when Windows transparency is unavailable or disabled.'
        )
        self.backdrop.update()

    def apply_theme(self, *_):
        size = self.font_size.value()
        bolder = self.bold_regular.isChecked()
        base_font = QFont('Inter')
        base_font.setPixelSize(size)
        base_font.setWeight(QFont.Weight.DemiBold if bolder else QFont.Weight.Normal)
        QApplication.instance().setFont(base_font)
        self.setStyleSheet(stylesheet(self.dark, size, bolder))
        c = DARK if self.dark else LIGHT
        for button, name, primary in self.buttons:
            if button is self.theme_button:
                name = 'sun' if self.dark else 'moon'
                action = 'Switch to light mode' if self.dark else 'Switch to dark mode'
                button.setToolTip(action)
                button.setAccessibleName(action)
            color = (
                '#ffffff'
                if primary
                else c['accent_text']
                if button in (self.review_nav, self.drafts_nav, self.history_nav, self.settings_nav, self.about_nav, self.theme_button, self.pin_button)
                else c['text']
            )
            button.setIcon(icon(name, color))
        if hasattr(self, 'about_icon'):
            self.about_icon.setPixmap(icon('scan', c['accent'], 36).pixmap(36, 36))
        self.offline.setStyleSheet(f'color:{c["ok"]}; font-size:{size - 1}px;')
        self.backdrop.dark = self.dark
        self._apply_window_backdrop()
        self.view.dark = self.dark
        self.view.font_size_delta = size - 14
        self.view.bold_regular = bolder
        self.view.viewport().update()
        self._layout_state = None
        self._update_layout()
        nav = {1: self.settings_nav, 2: self.about_nav}.get(self.pages.currentIndex(), self.review_nav)
        self._select_nav(nav)

    def _load_preferences(self):
        self._loading_prefs = True
        try:
            data = load_preferences(self.data_dir)
            if not data:
                return
            self.dark = bool(data.get('dark', False))
            self.glass_toggle.setChecked(bool(data.get('glass', True)))
            for control in (self.font_size, self.bold_regular, self.include_ref_toggle):
                control.blockSignals(True)
            size = data.get('font_size', 14)
            self.font_size.setValue(max(12, min(20, size)) if type(size) is int else 14)
            self.bold_regular.setChecked(data.get('bold_regular') is True)
            self.restore_toggle.setChecked(data.get('restore_last_load', True) is not False)
            self.include_ref_toggle.setChecked(data.get('include_reference_id') is True)
            self.set_clipboard_watch(bool(data.get('clipboard_watch', False)))
            self.set_always_on_top(bool(data.get('always_on_top', False)))
            recent = data.get('recent_commodities', [])
            if isinstance(recent, list):
                self.recent_commodities = [str(x).strip() for x in recent if isinstance(x, str) and x.strip()][:30]
                self._refresh_commodity_model()
            quick = data.get('quick_commodities')
            if isinstance(quick, list):
                cleaned_quick = [sanitize_free_text(x) for x in quick if isinstance(x, str) and sanitize_free_text(x)]
                if cleaned_quick:
                    self.quick_commodities = cleaned_quick[:6]
                    self.quick_commodities_edit.setText(', '.join(self.quick_commodities))
                    self._rebuild_commodity_chips()
            geom = data.get('window_geometry')
            if isinstance(geom, dict):
                self._restored_geometry = geom
        finally:
            for control in (self.font_size, self.bold_regular, self.include_ref_toggle):
                control.blockSignals(False)
            self._loading_prefs = False

    def _refresh_commodity_model(self):
        combined = []
        for item in self.recent_commodities + DEFAULT_COMMODITIES:
            if item and item not in combined:
                combined.append(item)
        self._commodity_model.setStringList(combined)

    def _record_recent_commodity(self, value):
        value = str(value).strip()
        if not value:
            return
        self.recent_commodities = [value] + [x for x in self.recent_commodities if x.casefold() != value.casefold()]
        self.recent_commodities = self.recent_commodities[:30]
        self._refresh_commodity_model()

    def _save_preferences(self):
        geom = None
        if not self.isMinimized():
            rect = self.normalGeometry() if self.isMaximized() else self.geometry()
            geom = {
                'x': rect.x(),
                'y': rect.y(),
                'width': rect.width(),
                'height': rect.height(),
                'maximized': self.isMaximized(),
            }
        return save_preferences(
            self.data_dir,
            {
                'dark': self.dark,
                'glass': self.glass_toggle.isChecked(),
                'font_size': self.font_size.value(),
                'bold_regular': self.bold_regular.isChecked(),
                'clipboard_watch': self.watch_button.isChecked(),
                'restore_last_load': self.restore_toggle.isChecked(),
                'include_reference_id': self.include_ref_toggle.isChecked(),
                'always_on_top': self.pin_button.isChecked(),
                'recent_commodities': self.recent_commodities[:30],
                'quick_commodities': self.quick_commodities[:6],
                'window_geometry': geom,
            },
        )

    def _session_signature(self):
        # Keep no extra copy of the source text after clearing local records.
        return (tuple(self.fields().items()), hashlib.sha256(self.ocr_text.toPlainText().encode()).digest())

    def _save_session_state(self):
        if self._cleared_session is not None:
            if self._cleared_session == self._session_signature():
                return
            self._cleared_session = None
        if not hasattr(self, 'restore_toggle') or not self.restore_toggle.isChecked():
            clear_session_state(self.data_dir)
            return
        fields = self.fields()
        ocr = self.ocr_text.toPlainText()
        if not any(fields.values()) and not ocr.strip():
            clear_session_state(self.data_dir)
            return
        saved = save_session_state(
            self.data_dir,
            {
                'version': 1,
                'fields': fields,
                'manual_keys': sorted(self.manual_keys),
                'ocr_text': ocr,
                'draft_id': self.draft_id,
                'insights': sanitize_insights(self.insights),
                'source_name': self.source_name,
            },
        )

        if not saved:
            self.status('Could not save this session. Check folder permissions or shorten the OCR text.')

    def _restore_session(self):
        data = load_session_state(self.data_dir)
        if not data:
            return
        fields = data.get('fields')
        ocr = str(data.get('ocr_text', ''))
        if not isinstance(fields, dict) or (not any(str(v).strip() for v in fields.values()) and not ocr.strip()):
            return
        self._restoring_session = True
        try:
            self.populate(fields)
            manual = data.get('manual_keys')
            if isinstance(manual, list):
                self.manual_keys = {k for k in self.entries if k in manual}
            self.ocr_text.setPlainText(ocr)
            draft_id = str(data.get('draft_id', '') or '')
            self.draft_id = draft_id if is_valid_draft_id(draft_id) else None
            self.insights = sanitize_insights(data.get('insights'))
            self._render_insights()
            self.source_name = 'Restored working load'
            self.source_label.setText('Restored working load · no screenshot')
            self.capture_name.setText('Restored session')
            self.capture_meta.setText('Previous unsaved fields restored')
            self.update_duplicate_notice()
            self.status('Restored your last working load.')
        finally:
            self._restoring_session = False

    def _on_ocr_text_changed(self):
        if not self.updating and not self._restoring_session and hasattr(self, '_session_timer'):
            self._session_timer.start()

    def status(self, message):
        self.status_label.setText(message)
        self.status_label.setToolTip(message)

    def fields(self):
        return {k: e.text().strip() for k, e in self.entries.items()}

    def field_edited(self, key):
        if self.updating:
            return
        entry = self.entries[key]
        if key in FREE_TEXT_FIELDS:
            raw_text = entry.text()
            cleaned = sanitize_free_text(' '.join(raw_text.splitlines()))
            if cleaned != raw_text and ('\n' in raw_text or '\r' in raw_text or '\u00a0' in raw_text or '\t' in raw_text):
                pos = entry.cursorPosition()
                self.updating = True
                entry.setText(cleaned)
                entry.setCursorPosition(min(pos, len(cleaned)))
                self.updating = False
        self.manual_keys.add(key)
        if key == 'reference_id':
            self.duplicate_button.hide()
        self.scan_failed = False
        self.refresh_offer()

    def swap_locations(self):
        pu = self.entries['pu_location'].text()
        de = self.entries['del_location'].text()
        if not pu.strip() and not de.strip():
            return
        self.updating = True
        self.entries['pu_location'].setText(de)
        self.entries['del_location'].setText(pu)
        self.updating = False
        self.manual_keys.update(('pu_location', 'del_location'))
        self.scan_failed = False
        self.refresh_offer()
        self.status('Swapped pickup and delivery cities.')

    def _set_commodity_quick(self, value):
        self.entries['commodity'].setText(value)
        self.field_edited('commodity')
        self.status(f'Commodity set to “{value}”.')

    def _validated_total_miles(self, fields=None):
        fields = fields if fields is not None else self.fields()
        safe = dict(fields)
        for k in validate_fields(fields):
            if fields.get(k, '').strip():
                safe[k] = ''
        try:
            return total_miles(safe)
        except ValueError:
            return None

    def _bump_max_rate(self, delta_amount, percent):
        total = self._validated_total_miles()
        new_value, err = compute_bumped_max_rate(
            self.entries['max_rate'].text(),
            self.entries['rate'].text(),
            delta_amount=delta_amount,
            percent=percent,
            total_mi=total,
        )
        if new_value is None:
            if err:
                self.status(err)
            return
        self.entries['max_rate'].setText(new_value)
        self.field_edited('max_rate')
        self.status(f'Max rate set to ${new_value}.')

    def _reset_max_rate_to_rate(self):
        raw_rate = self.entries['rate'].text().strip()
        try:
            base = rate_value(raw_rate)
        except ValueError:
            return
        if base <= 0:
            return
        display = format(base.normalize(), 'f') if '.' in format(base, 'f') else format(base, 'f')
        if '.' in display:
            display = display.rstrip('0').rstrip('.')
        self.entries['max_rate'].setText(display)
        self.field_edited('max_rate')
        self.status(f'Max rate reset to posted Rate (${display}).')

    def _apply_max_rate_shortcut(self):
        if self.updating:
            return
        entry = self.entries['max_rate']
        text = entry.text().strip()
        if not text.startswith('@'):
            return
        total = self._validated_total_miles()
        computed = parse_rpm_shortcut(text, total)
        if computed is not None:
            entry.setText(computed)
            self.field_edited('max_rate')
            self.status(f'Max rate calculated from {text} × {total:,f} mi = ${computed}.')
        elif total is None or total <= 0:
            self.status('Enter deadhead and loaded miles first to calculate @RPM.')

    def _copy_contact(self, text):
        QApplication.clipboard().setText(text)
        self.status(f'Copied broker contact “{text}” to clipboard.')

    def _render_insights(self):
        if not hasattr(self, 'insights_frame'):
            return
        while self.insights_chips.count():
            item = self.insights_chips.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        insights = self.insights or {}
        equipment = str(insights.get('equipment') or '').strip()
        alerts = [str(a) for a in insights.get('alerts', []) if a]
        phones = [str(p) for p in insights.get('phones', []) if p]
        emails = [str(e) for e in insights.get('emails', []) if e]
        comments = str(insights.get('comments') or '').strip()
        if equipment:
            self.equip_chip.setText(equipment)
            self.equip_chip.show()
        else:
            self.equip_chip.hide()
        col, row = 0, 0
        max_cols = 3
        for alert in alerts:
            chip = self.label(f'⚠ {alert}', 'alertChip')
            self.insights_chips.addWidget(chip, row, col)
            col += 1
            if col >= max_cols:
                col = 0
                row += 1
        for contact in phones + emails:
            btn = QPushButton(contact)
            btn.setObjectName('chipBtn')
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(f'Copy {contact} to clipboard')
            btn.clicked.connect(lambda _=False, c=contact: self._copy_contact(c))
            self.insights_chips.addWidget(btn, row, col)
            col += 1
            if col >= max_cols:
                col = 0
                row += 1
        self.insights_chips.setColumnStretch(max_cols, 1)
        if comments:
            oneline = ' '.join(comments.splitlines())
            short = oneline[:177] + '…' if len(oneline) > 180 else oneline
            self.insights_comments.setText(f'Comments: {short}')
            self.insights_comments.setToolTip(comments)
            self.insights_comments.show()
        else:
            self.insights_comments.hide()
        visible = bool(equipment or alerts or phones or emails or comments)
        self.insights_frame.setVisible(visible)

    def refresh_offer(self, *_):
        if not hasattr(self, 'offer') or self.updating:
            return
        fields = self.fields()
        self.errors = validate_fields(fields)
        missing = [k for k in FIELD_LABELS if not fields.get(k, '').strip()]
        invalid = {k: v for k, v in self.errors.items() if fields.get(k, '').strip()}
        safe = dict(fields)
        for key in invalid:
            safe[key] = ''
        include_ref = hasattr(self, 'include_ref_toggle') and self.include_ref_toggle.isChecked()
        try:
            preview = format_offer(safe, include_reference=include_ref)
        except ValueError:
            preview = 'Correct the highlighted fields to build this offer.'
        self._set_offer_text(preview)

        for key, entry in self.entries.items():
            state = (
                'invalid'
                if key in invalid
                else 'review'
                if key in ('max_rate', 'commodity') and key in missing
                else 'missing'
                if key in missing
                else 'valid'
            )
            if entry.property('state') != state:
                entry.setProperty('state', state)
                entry.style().unpolish(entry)
                entry.style().polish(entry)
            if key in missing:
                hint = (
                    'Enter any commodity or pick a quick chip before copying.'
                    if key == 'commodity'
                    else 'Enter this detail or deliberately copy a draft with a placeholder.'
                )
            else:
                hint = (
                    'Manually edited.'
                    if key in self.manual_keys
                    else 'Click to highlight the original screenshot text.'
                    if key in self.evidence
                    else 'Optional DAT reference ID.'
                    if key == 'reference_id'
                    else 'Review against the source.'
                )
            entry.setToolTip(invalid.get(key, hint))

        self.field_captions['max_rate'].setText(
            'Max rate · USD   ⚠ Needs review' if 'max_rate' in missing or 'max_rate' in invalid else 'Max rate · USD'
        )
        if 'commodity' in missing:
            self.review_label.setText('Commodity is empty — enter it or pick a quick option when copying.')
        elif invalid:
            self.review_label.setText(
                'Please correct: ' + '; '.join(FIELD_LABELS.get(k, k) + ': ' + str(v) for k, v in list(invalid.items())[:2])
            )
        elif missing:
            names = [FIELD_LABELS[k] for k in missing]
            self.review_label.setText(f'{len(missing)} missing detail' + ('s' if len(missing) != 1 else '') + '\n' + ', '.join(names))
        else:
            self.review_label.setText('All details present. Review against the source, then copy.')

        self.draft_badge.setText('Review' if not missing and not invalid else 'Draft')
        self.copy_button.setEnabled(not self.busy and any(fields.values()))
        self.save_button.setEnabled(not self.busy and any(fields.values()))
        pu = fields.get('pu_location', '')
        de = fields.get('del_location', '')
        self.route_title.setText(f'{pu or "Pickup"}  →  {de or "Delivery"}')
        self.swap_button.setEnabled(bool(pu or de))

        self.all_in_chip.setText('— all-in')
        self.loaded_chip.setText('— loaded')
        self.total_chip.setText('— total')
        dh = miles_value(safe['deadhead']) if safe['deadhead'] else None
        miles = miles_value(safe['miles']) if safe['miles'] else None
        self.deadhead_label.setText(f'Deadhead {dh if dh is not None else "—"} mi')
        self.loaded_label.setText(f'Loaded {miles if miles is not None else "—"} mi')
        self.mileage_bar.setValue(0)
        self.metrics_label.setText('Enter rate and miles for per-mile rates')

        total = total_miles(safe)
        if total is not None:
            self.total_chip.setText(f'{total:,f} mi  total')
            if miles is not None and total > 0:
                self.mileage_bar.setValue(max(0, min(1000, round(miles / total * 1000))))

        rate = rate_value(safe['rate']) if safe['rate'] else None
        max_rate = rate_value(safe['max_rate']) if safe['max_rate'] else None
        rpm_ready = (
            fields.get('max_rate', '').strip().startswith('@')
            and parse_rpm_shortcut(fields['max_rate'], total) is not None
        )
        can_bump_up = (max_rate is not None and max_rate > 0) or (rate is not None and rate > 0) or rpm_ready
        for btn in self.positive_bump_buttons:
            btn.setEnabled(can_bump_up)
        if self.negative_bump_button is not None:
            active_base = max_rate if (max_rate is not None and max_rate > 0) else rate
            self.negative_bump_button.setEnabled(active_base is not None and active_base > Decimal('100'))
        self.reset_max_button.setVisible(
            rate is not None and rate > 0 and max_rate is not None and max_rate != rate
        )

        if rate is not None and miles and miles > 0:
            self.loaded_chip.setText(f'${rate / miles:.2f}/mi  loaded')
        if rate is not None and total is not None and total > 0:
            self.all_in_chip.setText(f'${rate / total:.2f}/mi  all-in')
            if max_rate is not None:
                diff = max_rate - rate
                delta_text = ''
                if diff > 0:
                    delta_text = f' (+${diff:,.0f})'
                elif diff < 0:
                    delta_text = f' (-${abs(diff):,.0f})'
                self.metrics_label.setText(f'Rate ${rate / total:.2f}/mi · Max ${max_rate / total:.2f}/mi{delta_text}')
            else:
                self.metrics_label.setText(f'Rate ÷ {total:,f} mi = ${rate / total:.2f}/mi')
        elif max_rate is not None and total is not None and total > 0:
            self.metrics_label.setText(f'Max ${max_rate / total:.2f}/mi all-in')

        warnings = sanity_warnings(safe)
        if warnings:
            self.sanity_label.setText('⚠ ' + '  '.join(warnings))
            self.sanity_label.show()
        else:
            self.sanity_label.hide()
        if not self._restoring_session:
            self._session_timer.start()

    def remember_load(self):
        if self.busy and self.load_history and not any(self.fields().values()):
            return
        if not any(self.fields().values()) and self.image is None and not self.ocr_text.toPlainText().strip():
            return
        snap = LoadSnapshot(
            self.fields(),
            set(self.manual_keys),
            self.draft_id,
            self.image,
            self.source_name,
            self.capture_name.text(),
            self.capture_meta.text(),
            self.ocr_text.toPlainText(),
            self.source_tabs.currentIndex(),
            self.view.selection,
            self.evidence,
            self.detected,
            self.last_scan_image,
            self.scan_origin,
            self.scan_failed or self.busy,
            dict(self.insights),
        )
        self.load_history.append(snap)
        # Rescans often share the original screenshot. Count its storage once.
        sizes = {}
        for depth, prior in enumerate(reversed(self.load_history), start=1):
            for img in (prior.image, prior.scan_image):
                if img is not None:
                    sizes[img.cacheKey()] = img.sizeInBytes()
            if depth > 10 or (depth > 1 and sum(sizes.values()) > UNDO_IMAGE_BUDGET):
                del self.load_history[:len(self.load_history) - depth + 1]
                break
        self.undo_button.setEnabled(True)
        self.undo_button.setToolTip(f'Restore previous load ({len(self.load_history)} in history)')

    def undo_load(self):
        if not self.load_history:
            return
        prior = self.load_history.pop()
        self.reset_record()
        self.undo_button.setEnabled(bool(self.load_history))
        self.undo_button.setToolTip(
            f'Restore previous load ({len(self.load_history)} in history)'
            if self.load_history
            else 'Restore the load before the last scan or replacement'
        )
        self.set_capture(prior.image, prior.source_name)
        self.capture_name.setText(prior.capture_name)
        self.capture_meta.setText(prior.capture_meta)
        self.view.restore_selection(prior.selection)
        self.draft_id = prior.draft_id
        self.evidence = prior.evidence
        self.detected = prior.detected
        self.insights = dict(prior.insights) if prior.insights else {}
        self._render_insights()
        self.populate(prior.fields)
        self.manual_keys = prior.manual_keys
        self.last_scan_image = prior.scan_image
        self.scan_origin = prior.scan_origin
        self.scan_failed = prior.retry
        self.retry_button.setVisible(prior.retry and prior.scan_image is not None)
        self.ocr_text.setPlainText(prior.ocr_text)
        self.source_tabs.setCurrentIndex(prior.tab)
        self.show_review()
        self.refresh_offer()
        self.update_duplicate_notice()
        self.status('Previous load restored.')

    def reset_record(self, clear_source=True):
        self.controller.cancel(False)
        self.updating = True
        for entry in self.entries.values():
            entry.clear()
        self.manual_keys.clear()
        self.draft_id = None
        self.scan_failed = False
        self.evidence = {}
        self.detected = {}
        self.insights = {}
        self._last_revealed_field = None
        self._render_insights()
        self.view.clear_source_highlight()
        self.source_jump.hide()
        self.duplicate_button.hide()
        self.scan_origin = (0, 0)
        self.ocr_text.clear()
        if clear_source:
            self.image = None
            self.view.set_image(None)
            self.source_name = 'No image loaded'
            self.source_label.setText(self.source_name)
            self.capture_thumb.setPixmap(QPixmap())
            self.capture_thumb.setText('No screenshot yet')
            self.capture_name.setText(self.source_name)
            self.capture_meta.setText('Paste or browse an image')
            self.last_scan_image = None
        self.updating = False
        self.retry_button.hide()
        self.refresh_offer()

    def _set_offer_text(self, text):
        if self.offer.toPlainText() == text:
            return
        self.offer.setPlainText(text)
        cursor = self.offer.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        block = QTextBlockFormat()
        block.setLineHeight(165, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cursor.setBlockFormat(block)
        cursor.clearSelection()
        self.offer.setTextCursor(cursor)

    def new_load(self):
        if any(self.fields().values()) or self.image is not None or self.ocr_text.toPlainText():
            self.remember_load()
        self.reset_record()
        self.status('New load. Previous load details have been cleared.')

    def browse_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, 'Open a load screenshot', '', 'Images (*.png *.jpg *.jpeg *.bmp *.webp *.gif)'
        )
        if path:
            self.open_image(path)

    def open_image(self, path):
        raw_path = str(path)
        if raw_path.startswith(('\\\\', '//')):
            self.status('Network paths are blocked for security. Copy the screenshot to this PC first.')
            return
        path_obj = Path(raw_path)
        try:
            if not path_obj.is_file() or path_obj.stat().st_size > MAX_IMAGE_FILE_BYTES:
                self.status('This image file is missing or larger than 100 MB.')
                return
        except OSError:
            self.status('Could not access that image file.')
            return
        reader = QImageReader(str(path_obj))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid() and size.width() * size.height() > MAX_IMAGE_PIXELS:
            self.status('This image is too large. Crop or resize it below 80 megapixels.')
            return
        image = reader.read()
        if image.isNull():
            self.status('Could not open that image. Try a PNG or JPEG screenshot.')
            return
        self.load_image(image, path_obj.name)

    def load_image(self, image, name='Clipboard screenshot'):
        if image is None or image.isNull():
            return
        if image.width() * image.height() > MAX_IMAGE_PIXELS:
            self.status('This image is too large. Crop or resize it below 80 megapixels.')
            return
        self._pending_snip = False
        self._snip_timer.stop()
        self.remember_load()
        self.reset_record()
        self.set_capture(image, name)
        self.source_tabs.setCurrentIndex(0)
        self.show_review()
        self.begin_scan(self.image, False)

    def set_capture(self, image, name):
        self.image = image
        self.source_name = name
        self.view.set_image(image)
        if image is None:
            self.source_label.setText(name)
            return
        self.source_label.setText(f'{name}  ·  {image.width()} × {image.height()}')
        self.capture_thumb.setText('')
        self.capture_thumb.setPixmap(
            QPixmap.fromImage(self.image.scaled(
                202, 84, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            ))
        )
        self.capture_name.setText(name)
        self.capture_meta.setText(f'{image.width()} × {image.height()} · local image')

    def _clipboard_image(self):
        clipboard = QApplication.clipboard()
        mime = clipboard.mimeData()
        if mime is None or not mime.hasImage():
            return None, False
        img = clipboard.image()
        if img.isNull():
            data = mime.imageData()
            if isinstance(data, QImage) and not data.isNull():
                img = data
            else:
                pix = clipboard.pixmap()
                if not pix.isNull():
                    img = pix.toImage()
        return (None if img.isNull() else img), True

    def _cancel_pending_snip(self):
        if self._pending_snip:
            self._pending_snip = False
            self._snip_timer.stop()
            self.status('Snip canceled. You can still paste a screenshot with Ctrl+V.')

    def snip_screen(self):
        if sys.platform != 'win32':
            self.status('Screen snipping is only available on Windows.')
            return
        img, _ = self._clipboard_image()
        self._last_watched_hash = _image_digest(img) if img is not None else ''
        self._pending_snip = True
        self._clipboard_retries = 0
        try:
            os.startfile('ms-screenclip:')
            self._snip_timer.start()
            self.status('Select an area within 60 seconds. Press Esc in this window to stop waiting.')
        except OSError:
            self._pending_snip = False
            self.status('Could not launch Windows Snipping Tool. Press Win+Shift+S, then Ctrl+V.')

    def _schedule_clipboard_check(self):
        if not (self.watch_button.isChecked() or self._pending_snip):
            return
        if self.busy:
            self._pending_clipboard_check = True
            return
        self._clipboard_retries = 0
        self._clipboard_timer.start()

    def _on_clipboard_changed(self):
        if not (self.watch_button.isChecked() or self._pending_snip):
            return
        if self.busy:
            self._pending_clipboard_check = True
            return
        img, has_image = self._clipboard_image()
        if has_image and img is None and self._clipboard_retries < 2:
            self._clipboard_retries += 1
            QTimer.singleShot(200, self._on_clipboard_changed)
            return
        if not has_image or img is None:
            return
        if img.width() * img.height() > MAX_IMAGE_PIXELS:
            self._cancel_pending_snip()
            self.status('This image is too large. Crop or resize it below 80 megapixels.')
            return
        digest = _image_digest(img)
        if digest and digest != self._last_watched_hash:
            self._last_watched_hash = digest
            was_snip = self._pending_snip
            self._pending_snip = False
            self.load_image(img, 'Snipped screenshot' if was_snip else 'Auto-captured screenshot')

    def paste_image(self):
        clipboard = QApplication.clipboard()
        mime = clipboard.mimeData()
        if mime is not None and mime.hasImage():
            img, _ = self._clipboard_image()
            if img is None:
                self.status('Clipboard image could not be read. Try capturing the screenshot again.')
                return
            self.load_image(img)
        elif mime is not None and mime.hasUrls() and mime.urls() and mime.urls()[0].isLocalFile():
            self.open_image(mime.urls()[0].toLocalFile())
        elif mime is not None and mime.hasText():
            self._extract_new_text(mime.text())
        else:
            self.status('No image or load text on the clipboard. Capture a screenshot first, or use the OCR text tab.')

    def dragEnterEvent(self, event):
        mime = event.mimeData()
        if mime.hasImage() or (mime.hasUrls() and mime.urls() and mime.urls()[0].isLocalFile()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        mime = event.mimeData()
        urls = mime.urls()
        if urls and urls[0].isLocalFile():
            self.open_image(urls[0].toLocalFile())
            event.acceptProposedAction()
        elif mime.hasImage():
            data = mime.imageData()
            img = data if isinstance(data, QImage) else QImage()
            if not img.isNull():
                self.load_image(img, 'Dropped screenshot')
                event.acceptProposedAction()

    def update_selection(self):
        enabled = self.view.selection is not None and not self.busy
        self.rescan_button.setEnabled(enabled)
        self.crop_new_button.setEnabled(enabled)

    def scan_selection(self, preserve):
        if self.image is None or self.view.selection is None:
            return
        box = clamp_crop(self.view.selection, (self.image.width(), self.image.height()))
        if box is None:
            self.status('Select an area inside the screenshot.')
            return
        x0, y0, x1, y1 = box
        cropped = self.image.copy(x0, y0, x1 - x0, y1 - y0)
        self.remember_load()
        if not preserve:
            self.reset_record(clear_source=False)
        self.begin_scan(cropped, preserve, (x0, y0))

    def begin_scan(self, image, preserve, origin=(0, 0)):
        self.scan_failed = False
        self.last_scan_image = image
        self.last_scan_preserve = preserve
        self.scan_origin = origin
        self.retry_button.hide()
        self.status('Reading the screenshot locally… You can cancel this scan.')
        self.controller.start(image, preserve)

    def retry_scan(self):
        if self.last_scan_image is not None:
            if any(self.fields().values()):
                self.remember_load()
            self.begin_scan(self.last_scan_image, True, self.scan_origin)

    def set_busy(self, busy):
        self.busy = busy
        self.progress.setVisible(busy)
        self.cancel_button.setVisible(busy)
        self.extract_button.setEnabled(not busy)
        self.update_selection()
        self.refresh_offer()
        if not busy and self._pending_clipboard_check:
            self._pending_clipboard_check = False
            self._schedule_clipboard_check()

    def on_recognized(self, text, engine, preserve, layout=None, source_evidence=None):
        self.ocr_text.setPlainText(text)
        detected = parse_dat_text(text, layout=layout)
        self.detected = detected
        self.insights = sanitize_insights(parse_dat_insights(text, layout=layout))
        self._render_insights()
        self.view.clear_source_highlight()
        self.source_jump.hide()
        self.evidence = {}
        self._last_revealed_field = None
        if self.image is not None and source_evidence:
            from source_evidence import find_field_evidence
            dx, dy = self.scan_origin
            self.evidence = {
                key: [(x0 + dx, y0 + dy, x1 + dx, y1 + dy) for x0, y0, x1, y1 in boxes]
                for key, boxes in find_field_evidence(detected, source_evidence).items()
            }
        self.populate(detected, preserve or bool(self.manual_keys))
        self.update_duplicate_notice()
        self.scan_failed = False
        self.retry_button.hide()
        warnings = source_evidence.get('warnings', []) if isinstance(source_evidence, dict) else []
        message = ' '.join(w for w in warnings if isinstance(w, str))
        if not self.fields()['commodity']:
            message = (message + ' Enter the commodity from the DAT posting before copying.').strip()
        if not self.duplicate_button.isHidden():
            message = (message + ' A saved draft has this reference ID. Select View matching drafts to compare.').strip()
        self.status(f'{engine}. {message or "Review extracted fields against the source before copying."}')

    def populate(self, fields, preserve=False):
        self.updating = True
        for key, entry in self.entries.items():
            if preserve and key in self.manual_keys:
                continue
            if key == 'max_rate' and preserve:
                continue
            value = fields.get(key, '')
            entry.setText(str(value) if value is not None else '')
        if not preserve:
            self.manual_keys.clear()
        self.updating = False
        self.refresh_offer()

    def on_scan_failed(self, message):
        self.scan_failed = True
        self.retry_button.setVisible(self.last_scan_image is not None)
        self.status(message)
        self.refresh_offer()

    def extract_text(self):
        self._extract_new_text(self.ocr_text.toPlainText())

    def _extract_new_text(self, text):
        if len(text) > 100_000:
            self.status('Paste one load at a time. Source text is limited to 100,000 characters.')
            return
        text = text.strip()
        if not text:
            self.status('Paste the source text in the OCR text tab first.')
            return
        self.remember_load()
        self.reset_record(clear_source=True)
        self.source_name = 'Pasted text'
        self.source_label.setText('Pasted text · no screenshot')
        self.capture_name.setText('Pasted text')
        self.capture_meta.setText('No screenshot for this record')
        self.source_tabs.setCurrentIndex(1)
        self.on_recognized(text, 'Text extracted locally', False)

    def _show_copy_feedback(self):
        self._copy_feedback_timer.stop()
        self.copy_button.setText('Copied ✓')
        self.copy_button.setIcon(icon('check', '#ffffff'))
        self._copy_feedback_timer.start()

    def _reset_copy_button_feedback(self):
        self.copy_button.setText('Review & copy')
        self.copy_button.setIcon(icon('copy', '#ffffff'))

    def review_and_copy(self):
        if self.busy:
            return
        self._apply_max_rate_shortcut()
        self.refresh_offer()
        fields = self.fields()
        if not any(fields.values()):
            self.status('Add load details before copying.')
            return
        allow_blank_commodity = False
        if not fields['commodity']:
            if self.pages.currentIndex() != 0:
                self.show_review()
            entry = self.entries['commodity']
            self.workspace_scroll.ensureWidgetVisible(entry)
            box = QMessageBox(self)
            box.setWindowTitle('Commodity is empty')
            box.setText('No commodity is entered for this load.')
            box.setInformativeText('Enter one manually, or choose a quick option to continue copying.')
            fak_btn = box.addButton('Freight of All Kinds', QMessageBox.ButtonRole.ActionRole)
            unk_btn = box.addButton('Unknown', QMessageBox.ButtonRole.ActionRole)
            blank_btn = box.addButton('Leave blank (___)', QMessageBox.ButtonRole.DestructiveRole)
            manual_btn = box.addButton('Enter manually', QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(manual_btn)
            box.exec()
            clicked = box.clickedButton()
            if clicked is fak_btn:
                entry.setText('Freight of All Kinds')
                self.field_edited('commodity')
                fields = self.fields()
            elif clicked is unk_btn:
                entry.setText('Unknown')
                self.field_edited('commodity')
                fields = self.fields()
            elif clicked is blank_btn:
                allow_blank_commodity = True
            else:
                entry.setFocus()
                self.status('Enter the commodity from the DAT posting before copying.')
                return

        invalid = {k: v for k, v in self.errors.items() if fields.get(k, '').strip()}
        if invalid:
            key = next(iter(invalid))
            self.entries[key].setFocus()
            self.status('Correct the highlighted values before copying.')
            return

        missing = [FIELD_LABELS[k] for k in FIELD_LABELS if not fields.get(k, '').strip()]
        prompt_missing = [m for m in missing if not (allow_blank_commodity and m == FIELD_LABELS['commodity'])]
        if prompt_missing:
            box = QMessageBox(self)
            box.setWindowTitle('Copy an incomplete draft?')
            box.setText('Some details are missing. The copied offer will contain ___ placeholders.')
            box.setInformativeText(', '.join(missing))
            confirm = box.addButton('Copy draft', QMessageBox.ButtonRole.AcceptRole)
            cancel = box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(cancel)
            box.exec()
            if box.clickedButton() is not confirm:
                return

        include_ref = hasattr(self, 'include_ref_toggle') and self.include_ref_toggle.isChecked()
        try:
            text = format_offer(fields, include_reference=include_ref)
        except ValueError as exc:
            self.status(str(exc))
            return

        QApplication.clipboard().setText(text)
        self._set_offer_text(text)
        recorded = self.history_store.record(fields, text)
        self._show_copy_feedback()
        if fields.get('commodity'):
            self._record_recent_commodity(fields['commodity'])
            self._save_preferences()
        if recorded is None:
            self.status('Copied to clipboard, but history could not be saved. Check the local data folder.')
        else:
            self.status('Draft copied with placeholders.' if missing else 'Reviewed offer copied to clipboard.')

    def save_draft(self):
        if self.busy or not any(self.fields().values()):
            return
        try:
            identity = self.draft_store.save(
                fields=self.fields(),
                ocr_text=self.ocr_text.toPlainText(),
                source_name=self.source_name,
                manual_keys=self.manual_keys,
                draft_id=self.draft_id,
            )
            self.draft_id = identity
            self.update_duplicate_notice()
            self.status('Draft saved locally. Open it from Drafts; source images are not saved.')
        except OSError:
            self.status('Could not save the draft. Check folder access or shorten the OCR text.')

    def _saved_draft_records(self, reference=''):
        return self.draft_store.list_records(reference=reference, exclude_id=self.draft_id)

    def saved_drafts(self, reference=''):
        return [data for _, data in self._saved_draft_records(reference)]

    def update_duplicate_notice(self):
        reference = self.entries['reference_id'].text().strip()
        matches = self.saved_drafts(reference) if reference else []
        self.duplicate_button.setVisible(bool(matches))
        if matches:
            self.duplicate_button.setText(f'View matching draft{"s" if len(matches) > 1 else ""} ({len(matches)})')
            self.duplicate_button.setToolTip(f'Saved drafts with reference ID {reference}.')

    def _load_saved_record(self, data: dict, *, source_label: str, capture_name: str, capture_meta: str, status_msg: str):
        self.remember_load()
        self.reset_record()
        self.populate(data['fields'])
        self.ocr_text.setPlainText(str(data.get('ocr_text', '')))
        draft_id = str(data.get('id', ''))
        self.draft_id = draft_id if is_valid_draft_id(draft_id) else None
        manual = data.get('manual_keys')
        self.manual_keys = {key for key in self.entries if key in manual} if isinstance(manual, list) else set(data['fields'])
        self.source_name = source_label
        self.source_label.setText(source_label)
        self.capture_name.setText(capture_name)
        self.capture_meta.setText(capture_meta)
        self.source_tabs.setCurrentIndex(1)
        self.refresh_offer()
        self.update_duplicate_notice()
        self.status(status_msg)

    def open_drafts(self, *, reference=''):
        self._select_nav(self.drafts_nav)
        selected, deleted_current = open_drafts_dialog(
            self,
            self.draft_store,
            dark=self.dark,
            reference=reference,
            current_draft_id=self.draft_id,
        )
        if deleted_current:
            self.draft_id = None
            self.update_duplicate_notice()
        if selected is not None:
            self._load_saved_record(
                selected,
                source_label='Saved draft (source image not stored)',
                capture_name='Saved draft',
                capture_meta='Source image not stored',
                status_msg='Local draft opened. Review its details before copying.',
            )
        self.show_review()

    def open_history(self):
        self._select_nav(self.history_nav)

        def recopy(text: str):
            QApplication.clipboard().setText(text)
            self.status('Copied previous offer back to clipboard.')

        selected = open_history_dialog(self, self.history_store, dark=self.dark, on_recopy=recopy)
        if selected is not None:
            self._load_saved_record(
                {'fields': selected['fields'], 'ocr_text': selected.get('offer_text', '')},
                source_label='Reopened from history (source image not stored)',
                capture_name='Copy history entry',
                capture_meta=f"Copied {selected.get('copied_at', '')}",
                status_msg='Loaded previous offer into Review.',
            )
        self.show_review()

    def closeEvent(self, event):
        self.controller.shutdown()
        self._save_session_state()
        self._save_preferences()
        QApplication.instance().removeEventFilter(self)
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setStyle('Fusion')
    register_fonts()
    window = MainWindow()
    window.show()
    raise SystemExit(app.exec())


if __name__ == '__main__':
    main()
