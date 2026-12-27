"""Native widgets, local OCR process controller and Windows backdrop."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QPointF, QProcess, QTimer, Signal, QObject
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QIcon, QFont
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsPixmapItem

from storage import sweep_orphaned_temp_dirs


LIGHT = dict(bg='#edf1f9', text='#1d1d1f', muted='#505058', label='#494950',
             sidebar_label='#37373d', accent='#007AFF', accent_text='#0058B8',
             pane='#f0f3fb', card='rgba(255,255,255,200)',
             field='rgba(0,0,0,9)', button='rgba(255,255,255,210)',
             side='rgba(255,255,255,75)', selected='rgba(255,255,255,140)',
             edge='rgba(0,0,0,16)', hair='rgba(0,0,0,18)',
             soft='rgba(0,122,255,26)', primary='#0071E3',
             warning='#8A5A00', warningbg='rgba(201,138,0,17)',
             warningedge='rgba(201,138,0,115)', ok='#28A745')
DARK = dict(bg='#252d40', text='#f4f4f6', muted='#c3c9d5', label='#bec6d4',
            sidebar_label='#d1d1dc', accent='#0A84FF', accent_text='#5EB0FF',
            pane='#272f40', card='rgba(255,255,255,16)',
            field='rgba(0,0,0,26)', button='rgba(255,255,255,23)',
            side='rgba(255,255,255,16)', selected='rgba(255,255,255,31)',
            edge='rgba(255,255,255,20)', hair='rgba(255,255,255,20)',
            soft='rgba(10,132,255,46)', primary='#0A6FDB',
            warning='#FFD866', warningbg='rgba(255,214,10,18)',
            warningedge='rgba(255,214,10,107)', ok='#30D158')


_HEX_COLOR_RE = re.compile(r'^#[0-9A-Fa-f]{3}(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{5})?$')
_ICON_CACHE: dict[tuple[str, str, int], QPixmap] = {}


def icon(name: str, color='#244566', size=20) -> QIcon:
    color = color if isinstance(color, str) and _HEX_COLOR_RE.fullmatch(color) else '#244566'
    cache_key = (name, color, int(size))
    cached = _ICON_CACHE.get(cache_key)
    if cached is not None:
        return QIcon(cached)
    paths = {
        'paste': '<rect x="7" y="3" width="10" height="5" rx="2"/><path d="M7 5H5v16h14V5h-2M9 12h6M9 16h6"/>',
        'folder': '<path d="M3 7V5h7l2 3h9v12H3Z"/>',
        'scan': '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5M7 12h10"/>',
        'copy': '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 8V3H3v13h5"/>',
        'save': '<path d="M4 3h13l3 3v15H4ZM8 3v6h8V3M8 21v-7h8v7"/>',
        'sun': '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5"/>',
        'moon': '<path d="M20 15A9 9 0 0 1 9 3 9 9 0 1 0 20 15Z"/>',
        'fit': '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/><rect x="7" y="7" width="10" height="10" rx="1"/>',
        'plus': '<path d="M12 5v14M5 12h14"/>',
        'minus': '<path d="M5 12h14"/>',
        'history': '<path d="M3 10a9 9 0 1 1 2 9M3 4v6h6m3-3v6l4 2"/>',
        'reset': '<path d="M3 10a9 9 0 1 1 2 9M3 4v6h6"/>',
        'arrow': '<path d="M3 12h18m-6-6 6 6-6 6"/>',
        'shield': '<path d="M12 2 3 6v6c0 5 9 10 9 10s9-5 9-10V6Z"/><path d="m8 12 3 3 5-6"/>',
        'image': '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8" cy="8" r="1.5"/><path d="m3 17 6-6 4 4 3-3 5 5"/>',
        'close': '<path d="m6 6 12 12M6 18 18 6"/>',
        'review': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 12 3 3 6-7"/>',
        'settings': '<circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/>',
        'cpu': '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4m6-4v4M9 18v4m6-4v4M2 9h4m-4 6h4m12-6h4m-4 6h4"/>',
        'eye': '<path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6Z"/><circle cx="12" cy="12" r="3"/>',
        'trash': '<path d="M3 6h18M8 6V4h8v2m-9 0 1 14h8l1-14M10 11v5m4-5v5"/>',
        'info': '<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>',
        'pin': '<path d="M12 17v5M9 3h6l-1 6 3 3v2H7v-2l3-3Z"/>',
        'snip': '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4 8.12 15.88M14.47 14.48 20 20M8.12 8.12 12 12"/>',
        'swap': '<path d="M16 3l4 4-4 4M20 7H4M8 21l-4-4 4-4M4 17h16"/>',
        'check': '<path d="M5 12l5 5L20 7"/>',
    }
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24"><g fill="none" stroke="{color}" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">{paths.get(name, paths["image"])}</g></svg>'
    pix = QPixmap(size*2, size*2)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pix.setDevicePixelRatio(2)
    if len(_ICON_CACHE) >= 256:
        _ICON_CACHE.clear()
    _ICON_CACHE[cache_key] = pix
    return QIcon(pix)


def stylesheet(dark=False, font_size=14, bold_regular=False) -> str:
    c = DARK if dark else LIGHT
    css = f'''
    QWidget {{ color:{c['text']}; font-family:"Inter"; font-size:14px; font-weight:400; }}
    QMainWindow, QWidget#root {{ background:transparent; }}
    QDialog {{ background:{c['bg']}; }}
    QWidget#sidebar {{ background:transparent; }}
    QWidget#pane {{ background:{c['pane']}; border-left:1px solid {c['edge']}; }}
    QFrame#panel, QFrame#hero, QFrame#section {{ background:{c['card']}; border:1px solid {c['edge']}; border-radius:14px; }}
    QFrame#sideCard {{ background:{c['side']}; border:1px solid {c['edge']}; border-radius:12px; }}
    QFrame#toolbarGroup {{ background:{c['button']}; border:1px solid {c['edge']}; border-radius:9px; }}
    QLabel {{ background:transparent; border:0; }}
    QLabel#title {{ font-size:17px; font-weight:700; }}
    QLabel#routeTitle {{ font-size:23px; font-weight:600; }}
    QLabel#panelTitle, QLabel#sectionTitle {{ font-size:14px; font-weight:600; color:{c['muted']}; }}
    QLabel#muted {{ color:{c['muted']}; }}
    QLabel#small, QLabel#fieldLabel {{ font-size:13px; color:{c['label']}; }}
    QLabel#sideLabel {{ font-size:12px; font-weight:600; color:{c['sidebar_label']}; }}
    QLabel#badge {{ color:{c['muted']}; background:{c['field']}; border:1px solid {c['edge']}; border-radius:6px; padding:3px 8px; font-size:12px; font-weight:600; }}
    QLabel#warning {{ color:{c['warning']}; font-size:12px; }}
    QLabel#captureThumb {{ background:{c['field']}; border:1px solid {c['edge']}; border-radius:7px; color:{c['label']}; font-size:12px; }}
    QLabel#chip {{ color:{c['text']}; background:{c['field']}; border:1px solid {c['edge']}; border-radius:14px; min-height:26px; padding:0 11px; font-size:13px; font-weight:600; }}
    QLabel#accentChip {{ color:{c['accent_text']}; background:{c['soft']}; border:0; border-radius:14px; min-height:28px; padding:0 11px; font-size:13px; font-weight:600; }}
    QLabel#alertChip {{ color:{c['warning']}; background:{c['warningbg']}; border:1px solid {c['warningedge']}; border-radius:11px; padding:2px 8px; font-size:12px; font-weight:600; }}
    QLabel#infoChip {{ color:{c['muted']}; background:{c['field']}; border:1px solid {c['edge']}; border-radius:11px; padding:2px 8px; font-size:12px; font-weight:600; }}
    QPushButton {{ background:{c['button']}; border:1px solid {c['edge']}; border-radius:9px; padding:7px 11px; font-weight:500; min-height:26px; }}
    QPushButton:hover {{ background:{c['soft']}; }}
    QPushButton:pressed {{ background:{c['selected']}; }}
    QPushButton:focus {{ border:2px solid {c['accent']}; padding:6px 10px; }}
    QPushButton:disabled {{ color:{c['muted']}; }}
    QPushButton#primary {{ background:{c['primary']}; color:white; border-color:{c['primary']}; font-weight:600; min-height:38px; }}
    QPushButton#primary:hover {{ background:{c['accent']}; }}
    QPushButton#compact {{ padding:4px 7px; font-size:12px; min-height:22px; }}
    QPushButton#chipBtn {{ padding:2px 8px; font-size:12px; min-height:22px; border-radius:11px; font-weight:600; }}
    QPushButton#watchOn {{ border:0; border-radius:0; background:{c['soft']}; color:{c['accent_text']}; min-height:31px; padding:3px 8px; font-size:13px; font-weight:600; }}
    QPushButton#nav {{ background:transparent; border:0; text-align:left; min-height:34px; padding:4px 10px; }}
    QPushButton#nav:hover {{ background:{c['side']}; }}
    QPushButton#nav[selected="true"] {{ background:{c['selected']}; border:1px solid {c['edge']}; }}
    QPushButton#theme {{ min-width:32px; max-width:32px; min-height:32px; padding:0; background:{c['button']}; }}
    QPushButton#theme:hover {{ background:{c['soft']}; }}
    QPushButton#theme[selected="true"] {{ background:{c['soft']}; border-color:{c['accent']}; }}
    QPushButton#nav:focus {{ border:2px solid {c['accent']}; padding:3px 9px; }}
    QPushButton#theme:focus {{ border:2px solid {c['accent']}; }}
    QPushButton#toolbar {{ border:0; border-radius:0; background:transparent; min-height:31px; padding:3px 8px; font-size:13px; }}
    QPushButton#toolbar:hover {{ background:{c['soft']}; }}
    QLineEdit, QPlainTextEdit, QListWidget, QSpinBox {{ background:{c['field']}; border:1px solid {c['edge']}; border-radius:9px; padding:7px 10px; selection-background-color:{c['accent']}; selection-color:white; }}
    QLineEdit {{ font-size:14px; min-height:27px; placeholder-text-color:{c['label']}; }}
    QSpinBox {{ min-height:30px; }}
    QSpinBox QLineEdit {{ background:transparent; border:0; border-radius:0; padding:0; min-height:0; }}
    QLineEdit:focus, QPlainTextEdit:focus {{ border:2px solid {c['accent']}; }}
    QLineEdit[state="invalid"] {{ border:1px solid {c['warningedge']}; background:{c['warningbg']}; }}
    QLineEdit[state="review"] {{ border:1px solid {c['warningedge']}; background:{c['warningbg']}; }}
    QPlainTextEdit#offerText {{ font-family:"JetBrains Mono"; font-size:13px; padding:12px 14px; line-height:1.9; }}
    QCheckBox {{ spacing:7px; background:transparent; }}
    QCheckBox::indicator {{ width:34px; height:20px; border:1px solid {c['edge']}; border-radius:10px; background:{c['hair']}; }}
    QCheckBox::indicator:checked {{ background:{c['accent']}; border:1px solid {c['accent']}; }}
    QCheckBox:focus {{ color:{c['accent']}; }}
    QTabWidget::pane {{ border:0; background:transparent; }}
    QTabBar::base {{ border:0; background:transparent; }}
    QTabBar::tab {{ padding:6px 12px; border:1px solid transparent; border-radius:6px; color:{c['muted']}; background:{c['field']}; }}
    QTabBar::tab:selected {{ background:{c['button']}; border-color:{c['edge']}; color:{c['text']}; font-weight:500; }}
    QScrollArea {{ background:transparent; border:0; }}
    QScrollArea>QWidget>QWidget {{ background:transparent; }}
    QScrollBar:vertical {{ background:transparent; width:9px; margin:0; }}
    QScrollBar::handle:vertical {{ background:{c['hair']}; min-height:25px; border-radius:4px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
    QScrollBar:horizontal {{ background:transparent; height:9px; }}
    QScrollBar::handle:horizontal {{ background:{c['hair']}; min-width:25px; border-radius:4px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width:0; }}
    QSplitter::handle {{ background:transparent; width:10px; height:10px; }}
    QProgressBar {{ border:0; background:{c['hair']}; height:3px; border-radius:2px; color:transparent; }}
    QProgressBar::chunk {{ background:{c['accent']}; border-radius:2px; }}
    QToolTip {{ color:{c['text']}; background:{c['bg']}; border:1px solid {c['edge']}; padding:5px; }}
    QListWidget::item {{ padding:12px; border-bottom:1px solid {c['edge']}; }}
    QListWidget::item:selected {{ background:{c['soft']}; color:{c['text']}; }}
    QAbstractItemView {{ background:{c['bg']}; color:{c['text']}; border:1px solid {c['edge']}; selection-background-color:{c['soft']}; selection-color:{c['text']}; outline:0; }}
    '''
    delta = max(12, min(20, int(font_size))) - 14
    css = re.sub(r'font-size:(\d+)px', lambda m: f'font-size:{int(m[1]) + delta}px', css)
    if bold_regular:
        # Keep existing semibold/bold headings and emphasis at their original weight.
        css = re.sub(r'font-weight:(\d+)', lambda m: f'font-weight:{max(600, int(m[1]))}', css)
    return css


def apply_backdrop(window, dark: bool, enabled: bool) -> bool:
    """Documented Windows 11 Desktop Acrylic; fail safely to solid surfaces."""
    if sys.platform != 'win32':
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
            allowed = bool(winreg.QueryValueEx(key, 'EnableTransparency')[0])
        class HIGHCONTRAST(ctypes.Structure):
            _fields_ = [('cbSize', ctypes.c_uint), ('dwFlags', ctypes.c_uint), ('lpszDefaultScheme', ctypes.c_void_p)]
        class MARGINS(ctypes.Structure):
            _fields_ = [('left', ctypes.c_int), ('right', ctypes.c_int), ('top', ctypes.c_int), ('bottom', ctypes.c_int)]
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
        user32.SystemParametersInfoW.restype = wintypes.BOOL
        hc = HIGHCONTRAST(ctypes.sizeof(HIGHCONTRAST), 0, None)
        user32.SystemParametersInfoW(0x42, hc.cbSize, ctypes.byref(hc), 0)
        allowed = allowed and not bool(hc.dwFlags & 1) and sys.getwindowsversion().build >= 22621
        hwnd = wintypes.HWND(int(window.winId()))
        dwm = ctypes.WinDLL('dwmapi', use_last_error=True)
        dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwm.DwmSetWindowAttribute.restype = ctypes.c_long
        dwm.DwmExtendFrameIntoClientArea.argtypes = [wintypes.HWND, ctypes.POINTER(MARGINS)]
        dwm.DwmExtendFrameIntoClientArea.restype = ctypes.c_long
        mode = ctypes.c_int(int(dark))
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(mode), ctypes.sizeof(mode))
        style = ctypes.c_int(3 if enabled and allowed else 1)
        result = dwm.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(style), ctypes.sizeof(style))
        margins = MARGINS(*([-1]*4 if enabled and allowed and result == 0 else [0]*4))
        dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
        return result == 0 and enabled and allowed
    except (OSError, AttributeError):
        return False


class ScreenshotView(QGraphicsView):
    selectionChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setMinimumHeight(110)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName('Source screenshot; drag to select a load')
        self.item = None
        self.selection_item = None
        self.selection = None
        self.highlight_items = []
        self.anchor = None
        self.fit_mode = True
        self.dark = False
        self.font_size_delta = 0
        self.bold_regular = False
        self.setStyleSheet('background:transparent; border:0;')

    def set_image(self, image):
        self.scene().clear()
        self.highlight_items = []
        self.selection_item = None
        self.selection = None
        self.anchor = None
        self.item = None
        if image is not None and not image.isNull():
            self.item = self.scene().addPixmap(QPixmap.fromImage(image))
            self.scene().setSceneRect(self.item.boundingRect())
            self.fit_image()
            QTimer.singleShot(0,self.fit_image)
        self.viewport().update()
        self.selectionChanged.emit()

    def clear_source_highlight(self):
        """Remove evidence overlays without changing the user's scan crop."""
        for item in self.highlight_items:
            self.scene().removeItem(item)
        self.highlight_items = []

    def show_source_highlight(self, rects):
        """Show measured source rectangles in image pixels and reveal them."""
        self.clear_source_highlight()
        if self.item is None or not isinstance(rects, (tuple, list)):
            return False
        image_rect = self.item.boundingRect()
        combined = QRectF()
        pen = QPen(QColor('#FFD866' if self.dark else '#A85D00'), 2)
        pen.setCosmetic(True)
        for bounds in rects:
            try:
                left, top, right, bottom = (float(value) for value in bounds)
                if not all(math.isfinite(value) for value in (left, top, right, bottom)):
                    continue
                rect = QRectF(left, top, right-left, bottom-top)
                if rect.isEmpty() or not image_rect.contains(rect):
                    continue
            except (TypeError, ValueError, OverflowError):
                continue
            overlay = self.scene().addRect(rect, pen, QColor(255, 193, 7, 65))
            overlay.setZValue(10)
            overlay.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            self.highlight_items.append(overlay)
            combined = rect if combined.isEmpty() else combined.united(rect)
        if self.highlight_items:
            heights = sorted(item.rect().height() for item in self.highlight_items)
            legible_scale = 14 / heights[len(heights) // 2]
            fit_scale = min(max(1, self.viewport().width()-48) / combined.width(),
                            max(1, self.viewport().height()-48) / combined.height())
            target_scale = min(legible_scale, fit_scale, 12)
            current_scale = self.transform().m11()
            if target_scale > current_scale * 1.01:
                self.zoom(target_scale / current_scale)
            self.ensureVisible(combined, 24, 24)
        return bool(self.highlight_items)

    def restore_selection(self, bounds):
        """Restore an undo snapshot's crop as both state and visible outline."""
        if self.selection_item is not None:
            self.scene().removeItem(self.selection_item)
            self.selection_item = None
        self.anchor = None
        self.selection = None
        if self.item is not None and bounds is not None:
            try:
                left, top, right, bottom = (float(value) for value in bounds)
                if all(math.isfinite(value) for value in (left, top, right, bottom)):
                    rect = QRectF(left, top, right-left, bottom-top).intersected(self.item.boundingRect())
                    if rect.width() >= 5 and rect.height() >= 5:
                        pen = QPen(QColor('#0A84FF' if self.dark else '#007AFF'), 2)
                        pen.setCosmetic(True)
                        self.selection_item = self.scene().addRect(rect, pen, QColor(10,132,255,35))
                        self.selection_item.setZValue(5)
                        self.selection = (rect.left(), rect.top(), rect.right(), rect.bottom())
            except (TypeError, ValueError, OverflowError):
                pass
        self.selectionChanged.emit()
        return self.selection is not None

    def fit_image(self):
        self.fit_mode = True
        if self.item:
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.resetTransform()
            self.fitInView(self.item.boundingRect().adjusted(-8,-8,8,8), Qt.AspectRatioMode.KeepAspectRatio)

    def zoom(self, factor):
        if self.item:
            self.fit_mode = False
            current = self.transform().m11()
            if .03 <= current*factor <= 12:
                self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                self.scale(factor, factor)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.fit_mode:
            self.fit_image()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom(1.15 if event.angleDelta().y()>0 else 1/1.15)
            event.accept()
        else:
            super().wheelEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.item:
            point = self.mapToScene(event.position().toPoint())
            if self.item.boundingRect().contains(point):
                self.anchor = point
                if self.selection_item:
                    self.scene().removeItem(self.selection_item)
                pen = QPen(QColor('#0A84FF' if self.dark else '#007AFF'), 2)
                pen.setCosmetic(True)
                self.selection_item = self.scene().addRect(QRectF(point, point), pen, QColor(10, 132, 255, 35))
                self.selection_item.setZValue(5)
                self.selection = None
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.anchor is not None:
            if self.item is None or self.selection_item is None:
                self.anchor = None
            else:
                rect = QRectF(self.anchor,self.mapToScene(event.position().toPoint())).normalized().intersected(self.item.boundingRect())
                self.selection_item.setRect(rect)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.anchor is not None:
            if self.selection_item is None:
                self.anchor = None
                self.selection = None
                self.selectionChanged.emit()
                super().mouseReleaseEvent(event)
                return
            rect = self.selection_item.rect()
            self.selection = (rect.left(),rect.top(),rect.right(),rect.bottom()) if rect.width()>=5 and rect.height()>=5 else None
            self.anchor = None
            if self.selection is None:
                self.scene().removeItem(self.selection_item)
                self.selection_item = None
            self.selectionChanged.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def drawBackground(self, painter, rect):
        painter.fillRect(rect, QColor('#293e53' if self.dark else '#eaf2fc'))
        if self.item is None:
            # Text is drawn in viewport space so it remains readable at any zoom.
            painter.save()
            painter.resetTransform()
            r = self.viewport().rect()
            color = QColor('#adbed2' if self.dark else '#587392')
            painter.setPen(color)
            font = painter.font(); font.setPixelSize(15+self.font_size_delta); font.setBold(True); painter.setFont(font)
            painter.drawText(r.adjusted(12,-30,-12,-30),Qt.AlignmentFlag.AlignCenter,'Your screenshot goes here')
            font.setPixelSize(13+self.font_size_delta); font.setWeight(QFont.Weight.DemiBold if self.bold_regular else QFont.Weight.Normal); painter.setFont(font)
            painter.drawText(r.adjusted(12,24,-12,24),Qt.AlignmentFlag.AlignCenter,'Paste, browse, or drop an image\nEverything stays on this PC')
            painter.restore()


class OCRController(QObject):
    completed = Signal(str, str, bool, object, object)
    failed = Signal(str)
    busyChanged = Signal(bool)

    def __init__(self, parent=None, timeout_ms=60000, fallback_temp_dir=None, persistent=False):
        super().__init__(parent)
        self.process = None
        self.sequence = 0
        self.timeout_ms = timeout_ms
        self.fallback_temp_dir = Path(fallback_temp_dir) if fallback_temp_dir else None
        self.persistent = bool(persistent)
        self.jobs = {}
        self.daemon = None
        self._daemon_buffer = b""
        self._shutting_down = False
        self._idle = QTimer(self)
        self._idle.setSingleShot(True)
        self._idle.setInterval(120_000)
        self._idle.timeout.connect(self._retire_daemon)
        if self.fallback_temp_dir is not None:
            sweep_orphaned_temp_dirs(self.fallback_temp_dir)

    def _worker_command(self, flag: str, *extra: str):
        if getattr(sys, 'frozen', False):
            return sys.executable, [flag, *extra]
        return sys.executable, [str(Path(__file__).parent / 'main.py'), flag, *extra]

    def _create_temp_dir(self):
        try:
            return tempfile.TemporaryDirectory(prefix='dat-offer-')
        except OSError:
            if self.fallback_temp_dir is None:
                raise
            self.fallback_temp_dir.mkdir(parents=True, exist_ok=True)
            return tempfile.TemporaryDirectory(prefix='dat-offer-', dir=str(self.fallback_temp_dir))

    def _retire_daemon(self):
        # Detach first so a new scan during shutdown gets a fresh process.
        if self.process is not None or self.daemon is None:
            return
        proc, self.daemon = self.daemon, None
        self._daemon_buffer = b""
        proc.write(b'{"cmd":"quit"}\n')
        proc.closeWriteChannel()
        watchdog = QTimer(proc)
        watchdog.setSingleShot(True)
        watchdog.timeout.connect(proc.kill)
        watchdog.start(1500)

    def _ensure_daemon(self):
        self._idle.stop()
        if self.daemon is not None and self.daemon.state() != QProcess.ProcessState.NotRunning:
            return self.daemon
        proc = QProcess(self)
        self.daemon = proc
        self._daemon_buffer = b""
        proc.readyReadStandardOutput.connect(lambda p=proc: self._on_daemon_stdout(p))
        proc.finished.connect(lambda code, status, p=proc: self._on_daemon_finished(p, code))
        proc.errorOccurred.connect(lambda err, p=proc: self._on_daemon_error(p, err))
        program, args = self._worker_command('--ocr-worker-daemon')
        proc.start(program, args)
        return proc

    def warm_up(self):
        if self.persistent and not self._shutting_down:
            self._ensure_daemon()
            self._idle.start()

    def start(self, image, preserve=False):
        self.cancel(announce=False)
        self.sequence += 1
        sequence = self.sequence
        try:
            temp = self._create_temp_dir()
        except OSError:
            self.failed.emit('Could not create a temporary folder for OCR. Check folder permissions.')
            return
        image_path = str(Path(temp.name) / 'input.png')
        output_path = str(Path(temp.name) / 'result.json')
        if not image.save(image_path, 'PNG'):
            temp.cleanup()
            self.failed.emit('Could not prepare this image. Try saving it as PNG and opening it again.')
            return
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda s=sequence: self._timeout(s))
        if self.persistent:
            process = self._ensure_daemon()
            self.jobs[sequence] = (process, timer, temp, output_path, preserve)
            self.process = process
            self.busyChanged.emit(True)
            payload = (json.dumps({'id': sequence, 'image': image_path, 'output': output_path}) + '\n').encode('utf-8')
            if process.write(payload) == -1:
                self._error(sequence, QProcess.ProcessError.WriteError)
                return
            timer.start(self.timeout_ms)
            return

        process = QProcess(self)
        self.jobs[sequence] = (process, timer, temp, output_path, preserve)
        self.process = process
        process.finished.connect(lambda code, status, s=sequence: self._finished(s, code))
        process.errorOccurred.connect(lambda error, s=sequence: self._error(s, error))
        program, args = self._worker_command('--ocr-worker', image_path, output_path)
        self.busyChanged.emit(True)
        process.start(program, args)
        timer.start(self.timeout_ms)

    def _on_daemon_stdout(self, proc):
        if proc is not self.daemon:
            return
        self._daemon_buffer += bytes(proc.readAllStandardOutput())
        while b'\n' in self._daemon_buffer:
            raw_line, self._daemon_buffer = self._daemon_buffer.split(b'\n', 1)
            line = raw_line.decode('utf-8', errors='replace').strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            seq = msg.get('id')
            code = msg.get('code', 1)
            if isinstance(seq, int):
                self._finished(seq, int(code))

    def _on_daemon_finished(self, proc, code):
        if proc is self.daemon:
            self.daemon = None
            self._daemon_buffer = b""
        for seq, job in list(self.jobs.items()):
            if job[0] is proc:
                if seq == self.sequence and self.process is proc:
                    self.process = None
                    self.busyChanged.emit(False)
                    self.failed.emit('The local OCR worker ended unexpectedly. Please retry.')
                self._cleanup(seq, delete_process=False)
        proc.deleteLater()

    def _on_daemon_error(self, proc, error):
        if error == QProcess.ProcessError.FailedToStart:
            if proc is self.daemon:
                self.daemon = None
                self._daemon_buffer = b""
            for seq, job in list(self.jobs.items()):
                if job[0] is proc:
                    if seq == self.sequence and self.process is proc:
                        self.process = None
                        self.busyChanged.emit(False)
                        self.failed.emit('The local OCR worker could not start. Check the app files and try again.')
                    self._cleanup(seq, delete_process=False)
            proc.deleteLater()

    def _retry_cleanup(self, temp):
        try:
            temp.cleanup()
        except OSError:
            pass

    def _cleanup(self, sequence, delete_process=True):
        job = self.jobs.pop(sequence, None)
        if job:
            process, timer, temp, *_ = job
            timer.stop()
            timer.deleteLater()
            if delete_process and process is not self.daemon:
                process.deleteLater()
            try:
                temp.cleanup()
            except OSError:
                QTimer.singleShot(400, lambda t=temp: self._retry_cleanup(t))

    def _finished(self, sequence, code):
        job = self.jobs.get(sequence)
        if not job:
            return
        proc, _, _, output_path, preserve = job
        delete_proc = proc is not self.daemon
        if sequence != self.sequence:
            self._cleanup(sequence, delete_process=delete_proc)
            return
        self.process = None
        self.busyChanged.emit(False)
        try:
            data = json.loads(Path(output_path).read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                raise ValueError('OCR returned an invalid result. Please retry.')
            if not isinstance(data.get('text'), str) or not data['text'].strip():
                raise ValueError(data.get('error', 'No text was recognized. Try a tighter crop or a sharper image.'))
            if code != 0:
                raise ValueError(data.get('error', 'OCR could not finish. Please retry.'))
            self.completed.emit(data['text'], str(data.get('engine', 'Local OCR')), preserve, data.get('layout'), data.get('source_evidence'))
        except (OSError, ValueError, TypeError) as exc:
            self.failed.emit(str(exc) if isinstance(exc, ValueError) else 'OCR ended without a readable result. Retry or paste text in the OCR text tab.')
        finally:
            self._cleanup(sequence, delete_process=delete_proc)
            if proc is self.daemon and self.process is None and not self._shutting_down:
                self._idle.start()

    def _error(self, sequence, error):
        if sequence != self.sequence:
            return
        if error in (QProcess.ProcessError.FailedToStart, QProcess.ProcessError.WriteError):
            proc = self.process
            self.process = None
            self.busyChanged.emit(False)
            self.failed.emit('The local OCR worker could not start. Check the app files and try again.')
            if proc is not None and proc is self.daemon:
                self.daemon = None
                self._daemon_buffer = b""
                proc.kill()
            self._cleanup(sequence, delete_process=True)

    def _timeout(self, sequence):
        if sequence == self.sequence and self.process:
            self.cancel(announce=False)
            self.failed.emit(f'OCR took longer than {self.timeout_ms / 1000:g} seconds. Try a smaller crop, retry, or paste the load text in the OCR text tab.')

    def cancel(self, announce=True):
        if self.process is not None:
            process = self.process
            active_seq = self.sequence
            self.sequence += 1
            self.process = None
            if process is self.daemon:
                self.daemon = None
                self._daemon_buffer = b""
            process.kill()
            # Keep the canceled process alive until Windows confirms exit.
            # Its finished handler owns final cleanup, including deleteLater.
            if process.state() == QProcess.ProcessState.NotRunning:
                self._cleanup(active_seq)
            elif active_seq in self.jobs:
                self.jobs[active_seq][1].stop()
            self.busyChanged.emit(False)
            if announce:
                self.failed.emit('Scan canceled. Retry when ready, or enter the load details manually.')

    def shutdown(self):
        self._shutting_down = True
        self._idle.stop()
        self.cancel(False)
        if self.daemon is not None:
            daemon = self.daemon
            self.daemon = None
            self._daemon_buffer = b""
            if daemon.state() != QProcess.ProcessState.NotRunning:
                try:
                    daemon.write(b'{"cmd":"quit"}\n')
                    daemon.waitForBytesWritten(250)
                    if not daemon.waitForFinished(450):
                        daemon.kill()
                        daemon.waitForFinished(1000)
                except OSError:
                    daemon.kill()
            daemon.deleteLater()
        for sequence, job in list(self.jobs.items()):
            if sequence not in self.jobs:
                continue
            job[0].kill()
            job[0].waitForFinished(1500)
            self._cleanup(sequence)
