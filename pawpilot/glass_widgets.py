"""Qt surfaces and vector control icons for the desktop window."""

import os
import sys

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QRadialGradient
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QGraphicsDropShadowEffect, QStyle, QStyleOptionButton, QWidget,
)

from .glass import apply_native_glass, decide_mode


# Normalized center, radii, rotation, color. The narrower lights cross the
# broad color fields diagonally so they remain visible through the sheets.
BASE = "#ccdafa"
LIGHTS = (
    (0.03, 0.03, .52, .68, 40, "#5db9ff"),
    (0.15, 0.33, .40, .22, -50, "#48e0ee"),
    (0.51, 0.03, .45, .42, -30, "#9184ff"),
    (0.92, 0.02, .43, .64, -35, "#ff92c1"),
    (0.86, 0.26, .45, .18, -50, "#ffce9e"),
    (0.07, 0.97, .55, .57, -30, "#ae8dff"),
    (0.29, 0.81, .55, .20, -45, "#ffa3cf"),
    (0.67, 0.80, .57, .48, -35, "#509cff"),
    (0.94, 0.88, .48, .27, -45, "#44e2db"),
)


class GlassBackdrop(QWidget):
    def __init__(self):
        super().__init__()
        self.mode = "off"
        self.native_status = "not requested"
        self.setAutoFillBackground(False)

    def activate(self, hwnd):
        override = os.getenv("PAWPILOT_GLASS", "auto").strip().lower()
        if override not in ("painted", "off") and sys.platform == "win32":
            self.native_status = apply_native_glass(hwnd, dark=False)
        self.mode = decide_mode(sys.platform, override, self.native_status)
        self.update()

    def paintEvent(self, event):
        if self.mode == "native":
            return
        with QPainter(self) as painter:
            painter.fillRect(self.rect(), QColor(BASE))
            if self.mode == "painted":
                for x, y, rx, ry, angle, color in LIGHTS:
                    painter.save()
                    painter.scale(self.width(), self.height())
                    painter.translate(x, y)
                    painter.rotate(angle)
                    painter.scale(rx, ry)
                    glow = QRadialGradient(0, 0, 1)
                    glow.setColorAt(0, QColor(color))
                    edge = QColor(color)
                    edge.setAlpha(0)
                    glow.setColorAt(1, edge)
                    painter.fillRect(QRectF(-1, -1, 2, 2), glow)
                    painter.restore()


def shadow(widget):
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(22)
    effect.setOffset(0, 5)
    effect.setColor(QColor(45, 52, 132, 48))
    widget.setGraphicsEffect(effect)


def line_icon(path, color="#2b5caa", size=18):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path d="{path}" stroke="{color}" stroke-width="1.8" fill="none" '
           'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.transparent)
    with QPainter(pixmap) as painter:
        QSvgRenderer(svg.encode()).render(painter)
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


class GlassComboBox(QComboBox):
    """Draw a consistent disclosure arrow, including in editable pickers."""
    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.translate(self.width() - 17, self.height() // 2)
            pen = painter.pen()
            pen.setColor(QColor("#405788"))
            pen.setWidthF(1.6)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)
            painter.drawLine(-4, -2, 0, 2)
            painter.drawLine(0, 2, 4, -2)


class GlassCheckBox(QCheckBox):
    """Keep the checked state legible without relying on color alone."""
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            option = QStyleOptionButton()
            self.initStyleOption(option)
            rect = self.style().subElementRect(QStyle.SE_CheckBoxIndicator, option, self)
            with QPainter(self) as painter:
                painter.setRenderHint(QPainter.Antialiasing)
                painter.translate(rect.center())
                pen = painter.pen()
                pen.setWidth(2)
                pen.setColor(QColor("white"))
                pen.setCapStyle(Qt.RoundCap)
                painter.setPen(pen)
                painter.drawLine(-4, 0, -1, 3)
                painter.drawLine(-1, 3, 5, -3)
