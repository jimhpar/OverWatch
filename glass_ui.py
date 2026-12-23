"""Frosted-glass building blocks for the admin dashboard and the client.

Only drawing and small widgets live here. Nothing in this file touches the network.
Live screens are always painted sharp: only the window background is blurred, once.
"""

import json
import os
import sys
from functools import lru_cache

import cv2
import numpy as np
from config import Config
from PyQt6.QtCore import (QBuffer, QByteArray, QIODevice, QPointF, QRectF, QSize, Qt,
                          QTimer, pyqtSignal)
from PyQt6.QtGui import (QColor, QFont, QIcon, QImage, QImageReader, QLinearGradient,
                         QPainter, QPainterPath, QPen, QPixmap)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFrame, QLabel, QPushButton, QScrollArea,
                             QStyle, QStyleOptionButton, QVBoxLayout, QWidget)

ACCENT = "#F47321"
TEXT = "#FFFFFF"
TEXT_SOFT = "#D9D5D3"
STATUS = {
    "active": ("#34D399", "Active"),
    "idle": ("#FBBF24", "Idle"),
    "waiting": ("#FBBF24", "Connecting"),
    "offline": ("#F87171", "Offline"),
}

# 24x24 line icons
_ICONS = {
    "home": '<path d="M4 11l8-7 8 7v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z"/>',
    "groups": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.4-3.8 3-6 6.500-6s6.100 2.200 6.500 6"/><path d="M16 4.800a3.500 3.500 0 0 1 0 6.400M18.500 14.600c1.800.9 2.800 2.800 3 5.400"/>',
    "alert": '<path d="M4 10v4h3l8 4V6l-8 4z"/><path d="M18.500 9.500a4 4 0 0 1 0 5M8 14.500l1 5h2l-.7-4"/>',
    "bandwidth": '<path d="M4 18a9 9 0 1 1 16 0"/><path d="M12 14l4-5"/><circle cx="12" cy="14" r="1.200"/>',
    "settings": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "search": '<circle cx="11" cy="11" r="6.500"/><path d="M16 16l4.500 4.500"/>',
    "bell": '<path d="M6 10a6 6 0 0 1 12 0c0 5 2 6 2 7H4c0-1 2-2 2-7z"/><path d="M10 20.500h4"/>',
    "more": '<g fill="{c}" stroke="none"><circle cx="5.500" cy="12" r="1.700"/><circle cx="12" cy="12" r="1.700"/><circle cx="18.500" cy="12" r="1.700"/></g>',
    "left": '<path d="M14.500 5.500L8 12l6.500 6.500"/>',
    "right": '<path d="M9.500 5.500L16 12l-6.500 6.500"/>',
    "control": '<path d="M6 3.500l12.500 8-5.500 1.300L16 19l-2.800 1.300-2.900-6.200L6 18z" fill="{c}"/>',
    "expand": '<path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7"/>',
    "shrink": '<path d="M20 10h-6V4M4 14h6v6M14 10l6-6M10 14l-6 6"/>',
    "share": '<path d="M12 15V4M8 7.500L12 3.500l4 4M5 13v6a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-6"/>',
    "camera": '<path d="M4 8h3.500L9 5.500h6L16.500 8H20a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/><circle cx="12" cy="13" r="3.500"/>',
    "pin": '<path d="M9 4h6l-1 6 3 3v2H7v-2l3-3zM12 15v5.500"/>',
    "close": '<path d="M6 6l12 12M18 6L6 18"/>',
    "edit": '<path d="M5 19l1-4L16 5l3 3L9 18zM14 7l3 3"/>',
    "monitor": '<rect x="3" y="4.500" width="18" height="12" rx="1.500"/><path d="M9 20h6M12 16.500V20"/>',
    "back": '<path d="M16 5L7 12l9 7z"/>',
    "circle": '<circle cx="12" cy="12" r="7"/>',
    "square": '<rect x="6" y="6" width="12" height="12" rx="1.500"/>',
    "down": '<path d="M12 4v13M7 12.500l5 5 5-5"/>',
    "chevron": '<path d="M6 9.500l6 6 6-6"/>',
    "check": '<path d="M5 12.500l4.500 4.500L19 7.500"/>',
}


def resource_path(name):
    """Find a bundled file in PyInstaller, cx_Freeze and source layouts."""
    for base in (getattr(sys, "_MEIPASS", ""), os.path.dirname(os.path.abspath(__file__)),
                 os.path.dirname(sys.executable)):
        path = os.path.join(base, name) if base else ""
        if path and os.path.exists(path):
            return path
    return None


@lru_cache(maxsize=256)
def icon_pixmap(name, color=TEXT, size=20):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.800" stroke-linecap="round" stroke-linejoin="round">'
        f'{_ICONS[name].replace("{c}", color)}</svg>'
    )
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return pixmap


def icon(name, color=TEXT, size=20):
    return QIcon(icon_pixmap(name, color, size))


def set_taskbar_identity(window):
    """Tell the Windows taskbar which app this window belongs to and where its icon is.
    Without this Windows guesses, and can keep an empty icon it remembered during an update."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        class Guid(ctypes.Structure):
            _fields_ = [("data", ctypes.c_ubyte * 16)]

        class PropertyKey(ctypes.Structure):
            _fields_ = [("group", Guid), ("number", wintypes.DWORD)]

        class TextValue(ctypes.Structure):  # PROPVARIANT holding text
            _fields_ = [("kind", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3),
                        ("text", ctypes.c_wchar_p), ("unused", ctypes.c_void_p)]

        def guid(text):
            value = Guid()
            ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(value))
            return value

        if getattr(sys, "frozen", False):
            command, icon_source = f'"{sys.executable}"', f"{sys.executable},0"
        else:
            start = os.path.join(os.path.dirname(os.path.abspath(__file__)), "launcher.py")
            command, icon_source = f'"{sys.executable}" "{start}"', f"{resource_path('app_icon.ico')},0"

        store = ctypes.c_void_p()
        ctypes.oledll.shell32.SHGetPropertyStoreForWindow(
            wintypes.HWND(int(window.winId())), ctypes.byref(guid("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")),
            ctypes.byref(store))
        methods = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0],
                              ctypes.POINTER(ctypes.c_void_p))
        set_value = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(PropertyKey),
                                       ctypes.POINTER(TextValue))(methods[6])
        commit = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p)(methods[7])
        release = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(methods[2])
        try:
            group = guid("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}")  # System.AppUserModel
            for number, text in ((5, Config.WINDOWS_APP_ID), (2, command), (4, Config.APP_NAME), (3, icon_source)):
                set_value(store, PropertyKey(group, number), TextValue(31, (ctypes.c_ushort * 3)(), text))
            commit(store)
        finally:
            release(store)
    except Exception as e:
        print(f"[Taskbar] Could not set the icon: {e}")


def logo_pixmap(size):
    """The owner's logo, using the already cropped icon when it is available."""
    path = resource_path("app_icon.ico")
    pixmap = QIcon(path).pixmap(256, 256) if path else QPixmap()
    if pixmap.isNull():
        pixmap = QPixmap(resource_path("app_logo.png") or "")
    if pixmap.isNull():
        return pixmap
    pixmap.setDevicePixelRatio(1)
    pixmap = pixmap.scaled(size * 2, size * 2, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
    pixmap.setDevicePixelRatio(2)
    return pixmap


def make_button(text="", icon_name=None, kind="GlassButton", tooltip="", icon_color=TEXT, parent=None):
    """kind: GlassButton, GlassButtonPrimary, RoundButton, NavButton, DangerButton, SmallButton."""
    button = QPushButton(text, parent)
    button.setProperty("class", kind)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon_name:
        button.setIcon(icon(icon_name, "#1C1A19" if kind == "GlassButtonPrimary" else icon_color))
        button.setIconSize(QSize(18, 18))
    if tooltip:
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)
    return button


def restyle(widget, **properties):
    """Set dynamic properties used by style.qss and re-apply the style."""
    for key, value in properties.items():
        widget.setProperty(key, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def decode_scaled(jpeg_bytes, box, ratio=1.0):
    """Decode a JPEG straight to the size it is shown at. Much cheaper than a full decode."""
    if not jpeg_bytes or box.width() < 2 or box.height() < 2:
        return QPixmap()
    data = QByteArray(jpeg_bytes)
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    size = reader.size()
    if size.isValid():
        target = size.scaled(QSize(int(box.width() * ratio), int(box.height() * ratio)),
                             Qt.AspectRatioMode.KeepAspectRatio)
        if target.width() < size.width():
            reader.setScaledSize(target)
    image = reader.read()
    if image.isNull():
        return QPixmap()
    return QPixmap.fromImage(image)


def fit_rect(size, area):
    """Largest rectangle with the proportions of size, centred in area."""
    scaled = size.scaled(area.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
    return QRectF(area.x() + (area.width() - scaled.width()) / 2,
                  area.y() + (area.height() - scaled.height()) / 2,
                  scaled.width(), scaled.height())


def rounded(rect, radius):
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), radius, radius)
    return path


def paint_font(painter, size, weight=QFont.Weight.Normal):
    font = QFont("Segoe UI")
    font.setPixelSize(size)
    font.setWeight(weight)
    painter.setFont(font)


# --- Saved dashboard choices -------------------------------------------------

class DashboardState:
    """Pins, recent PCs, custom names, groups, order and background, kept in the user's home."""

    DEFAULTS = {"pinned": [], "recent": [], "names": {}, "known": {}, "groups": [],
                "group_of": {}, "order": [], "background": ""}
    # Names that many devices share, so they cannot identify one PC
    GENERIC_HOSTS = {"", "host", "localhost", "android", "android-device",
                     "workstation", "unknown"}

    def __init__(self):
        self.path = os.path.join(os.path.expanduser("~"), "overwatch_dashboard.json")
        self.data = {key: type(value)(value) for key, value in self.DEFAULTS.items()}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            for key, default in self.DEFAULTS.items():
                if isinstance(saved.get(key), type(default)):
                    self.data[key] = saved[key]
        except FileNotFoundError:
            pass
        except Exception as e:
            print(f"[Dashboard State Error] {e}")

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value

    def save(self):
        try:
            temp = self.path + ".tmp"
            with open(temp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
            os.replace(temp, self.path)
        except Exception as e:
            print(f"[Dashboard State Error] {e}")

    @classmethod
    def key_for(cls, client_id, info):
        """Computer name, so choices survive a changed IP address."""
        host = str(info.get("hostname", "")).strip()
        return client_id if host.lower() in cls.GENERIC_HOSTS else host


# --- Background --------------------------------------------------------------

def _default_room():
    """A soft, neutral office: ceiling light, window on the right, desk below."""
    w, h = 480, 270
    image = QImage(w, h, QImage.Format.Format_RGB888)
    painter = QPainter(image)
    wall = QLinearGradient(0, 0, 0, h)
    wall.setColorAt(0, QColor("#A8A29C"))
    wall.setColorAt(0.5, QColor("#86807A"))
    wall.setColorAt(1, QColor("#5C544D"))
    painter.fillRect(0, 0, w, h, wall)
    for rect, color in (
        (QRectF(60, 0, 150, 26), "#D8D4CF"), (QRectF(270, 0, 130, 18), "#CFCAC5"),
        (QRectF(405, 40, 62, 120), "#E4E2DF"), (QRectF(340, 55, 45, 95), "#BDB8B3"),
        (QRectF(0, 60, 48, 130), "#6B645E"), (QRectF(120, 95, 110, 60), "#6F6963"),
        (QRectF(0, 185, 300, 22), "#A79C90"), (QRectF(250, 200, 230, 18), "#94887C"),
        (QRectF(30, 210, 14, 60), "#3E3833"), (QRectF(200, 212, 14, 58), "#403A35"),
        (QRectF(380, 214, 60, 56), "#4A423B"),
    ):
        painter.fillRect(rect, QColor(color))
    painter.end()
    return image


def blurred_background(path=""):
    image = QImage(path) if path and os.path.exists(path) else QImage()
    if image.isNull():
        image = _default_room()
    image = image.scaledToWidth(480, Qt.TransformationMode.SmoothTransformation)
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    bits = image.constBits()
    bits.setsize(image.sizeInBytes())
    pixels = np.frombuffer(bits, np.uint8).reshape(image.height(), image.bytesPerLine())
    pixels = pixels[:, :image.width() * 3].reshape(image.height(), image.width(), 3)
    soft = cv2.GaussianBlur(pixels, (0, 0), 13)
    height, width = soft.shape[:2]
    return QPixmap.fromImage(
        QImage(soft.tobytes(), width, height, width * 3, QImage.Format.Format_RGB888))


class Backdrop(QWidget):
    """Paints the blurred picture behind everything. Blurred once, then cached."""

    def __init__(self, image_path="", parent=None):
        super().__init__(parent)
        self._cache = QPixmap()
        self.set_image(image_path)

    def set_image(self, path):
        self._source = blurred_background(path)
        self._cache = QPixmap()
        self.update()

    def paintEvent(self, event):
        if self._cache.size() != self.size():
            filled = self._source.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                         Qt.TransformationMode.SmoothTransformation)
            x = (filled.width() - self.width()) // 2
            y = (filled.height() - self.height()) // 2
            self._cache = filled.copy(x, y, self.width(), self.height())
            painter = QPainter(self._cache)
            painter.fillRect(self._cache.rect(), QColor(24, 20, 18, 50))
            painter.end()
        painter = QPainter(self)
        painter.drawPixmap(event.rect(), self._cache, event.rect())


# --- Small widgets -----------------------------------------------------------

class ElidedLabel(QLabel):
    """Cuts the end of long text, and shows all of it on hover."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full = ""
        self.setMinimumWidth(20)
        self.setText(text)

    def setText(self, text):
        self._full = text
        self.setToolTip(text)
        self._elide()

    def full_text(self):
        return self._full

    def _elide(self):
        width = max(10, self.contentsRect().width())
        super().setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, width))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setWidth(self.fontMetrics().horizontalAdvance(self._full) + 4)
        return hint

    def minimumSizeHint(self):
        return QSize(20, super().minimumSizeHint().height())


class CheckBox(QCheckBox):
    """The stylesheet draws the box, this adds the tick."""

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            option = QStyleOptionButton()
            self.initStyleOption(option)
            box = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
            QPainter(self).drawPixmap(box.center().x() - 7, box.center().y() - 7, icon_pixmap("check", "#1C1A19", 16))


class ComboBox(QComboBox):
    """The stylesheet draws the field, this adds the arrow."""

    def paintEvent(self, event):
        super().paintEvent(event)
        QPainter(self).drawPixmap(self.width() - 26, (self.height() - 16) // 2, icon_pixmap("chevron", TEXT_SOFT, 16))


class Toast(QLabel):
    """Short message that closes itself, so nobody has to press OK."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text, seconds=3):
        self.setText(text)
        self.adjustSize()
        area = self.parentWidget().rect()
        self.move((area.width() - self.width()) // 2, area.height() - self.height() - 90)
        self.show()
        self.raise_()
        self._timer.start(int(seconds * 1000))


def toast(widget, text, seconds=3):
    window = widget.window()
    if not hasattr(window, "_toast"):
        window._toast = Toast(window)
    window._toast.show_message(text, seconds)


class PcRow(QFrame):
    """One PC in the Pinned or Recent list, with a small live picture."""
    clicked = pyqtSignal(str)

    def __init__(self, key, name, card=None, parent=None):
        super().__init__(parent)
        self.key, self.name, self.card = key, name, card
        self.setFixedHeight(50)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip(name)
        self.setAccessibleName(f"Open {name}")

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.key)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit(self.key)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if self.underMouse() or self.hasFocus():
            painter.fillPath(rounded(self.rect(), 12), QColor(255, 255, 255, 34))

        thumb = QRectF(6, 7, 60, 36)
        painter.save()
        painter.setClipPath(rounded(thumb, 7))
        painter.fillRect(thumb, QColor(20, 18, 17, 190))
        pixmap = self.card.pixmap if self.card else QPixmap()
        if not pixmap.isNull():
            painter.drawPixmap(fit_rect(pixmap.size(), thumb), pixmap, QRectF(pixmap.rect()))
        else:
            painter.drawPixmap(QPointF(thumb.center().x() - 9, thumb.center().y() - 9),
                               icon_pixmap("monitor", "#A8A29E", 18))
        painter.restore()

        color, word = STATUS[self.card.status if self.card else "offline"]
        text_width = self.width() - 84
        paint_font(painter, 13, QFont.Weight.DemiBold)
        painter.setPen(QColor(TEXT))
        painter.drawText(QRectF(76, 6, text_width, 20), Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideRight, text_width))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(76, 32, 7, 7))
        paint_font(painter, 12)
        painter.setPen(QColor(TEXT_SOFT))
        painter.drawText(QRectF(89, 26, text_width - 13, 18), Qt.AlignmentFlag.AlignVCenter, word)


class PcListPanel(QFrame):
    """Glass panel holding PcRow items."""
    opened = pyqtSignal(str)

    def __init__(self, title, empty_text, parent=None):
        super().__init__(parent)
        self.setObjectName("GlassPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 14, 10, 10)
        layout.setSpacing(8)
        heading = QLabel(title, self)
        heading.setObjectName("PanelTitle")
        layout.addWidget(heading)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._body = QWidget()
        self._body.setObjectName("Clear")
        self._rows = QVBoxLayout(self._body)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(2)
        self._scroll.setWidget(self._body)
        layout.addWidget(self._scroll, stretch=1)
        self._empty_text = empty_text
        self.set_rows([])

    def set_rows(self, rows):
        """rows: list of (key, name, card or None)."""
        while self._rows.count():
            widget = self._rows.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        for key, name, card in rows:
            row = PcRow(key, name, card, self._body)
            row.clicked.connect(self.opened)
            self._rows.addWidget(row)
        if not rows:
            empty = QLabel(self._empty_text, self._body)
            empty.setObjectName("SoftText")
            empty.setWordWrap(True)
            empty.setContentsMargins(4, 0, 4, 0)
            self._rows.addWidget(empty)
        self._rows.addStretch()

    def refresh(self):
        for row in self._body.findChildren(PcRow):
            row.update()


def paint_status_pill(painter, x, y, status, extra=""):
    """Dot plus word, so status never depends on colour alone."""
    color, word = STATUS[status]
    text = f"{word}{extra}"
    paint_font(painter, 12, QFont.Weight.DemiBold)
    width = painter.fontMetrics().horizontalAdvance(text) + 32
    pill = QRectF(x, y, width, 24)
    painter.fillPath(rounded(pill, 12), QColor(20, 18, 17, 205))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(QRectF(x + 10, y + 8.5, 7, 7))
    painter.setPen(QColor(TEXT))
    painter.drawText(QRectF(x + 23, y, width - 23, 24), Qt.AlignmentFlag.AlignVCenter, text)
    return width


def paint_outline(painter, rect, radius, color, width=1.0):
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(color) if isinstance(color, str) else color, width))
    inset = width / 2
    painter.drawRoundedRect(QRectF(rect).adjusted(inset, inset, -inset, -inset), radius, radius)
