# src/ui/icons.py
"""Flat painter-drawn icons (96px canvas, scaled down by Qt).

Replaces QStyle.StandardPixmap glyphs, which read as Vista/MFC era.
Single-tone geometric pictograms in the Daemon palette; no assets/deps.
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

ACCENT = QColor("#5B8DEF")
DARK = QColor("#2C3E6B")
YELLOW = QColor("#F5C542")
WHITE = QColor("#FFFFFF")
S = 96


def _pen(color, width=6):
    pen = QPen(color)
    pen.setWidth(width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def make_icon(name: str) -> QIcon:
    pix = QPixmap(S, S)
    pix.fill(QColor(0, 0, 0, 0))
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    getattr(_Icons, name)(p)
    p.end()
    return QIcon(pix)


class _Icons:
    @staticmethod
    def talk(p):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ACCENT)
        p.drawRoundedRect(12, 14, 72, 46, 12, 12)
        p.drawPolygon(QPoint(24, 58), QPoint(44, 58), QPoint(26, 82))
        p.setBrush(WHITE)
        for x in (30, 48, 66):
            p.drawEllipse(x - 5, 32, 10, 10)

    @staticmethod
    def pin(p):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(DARK)
        p.drawEllipse(36, 10, 24, 24)
        p.setBrush(ACCENT)
        from PyQt6.QtCore import QPoint
        p.drawPolygon(QPoint(40, 30), QPoint(56, 30), QPoint(48, 84))
        p.setBrush(YELLOW)
        p.drawEllipse(44, 18, 8, 8)

    @staticmethod
    def moon(p):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ACCENT)
        p.drawEllipse(20, 16, 60, 60)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        p.drawEllipse(44, 8, 52, 52)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setBrush(YELLOW)
        p.drawEllipse(70, 66, 12, 12)

    @staticmethod
    def _speaker(p):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(DARK)
        p.drawRect(14, 40, 12, 18)
        from PyQt6.QtCore import QPoint
        p.drawPolygon(QPoint(26, 40), QPoint(48, 24), QPoint(48, 74), QPoint(26, 58))

    @classmethod
    def volume(cls, p):
        cls._speaker(p)
        p.setPen(_pen(ACCENT))
        p.drawArc(44, 28, 38, 42, -55 * 16, 110 * 16)
        p.drawArc(44, 22, 44, 54, -55 * 16, 110 * 16)

    @classmethod
    def mute(cls, p):
        cls._speaker(p)
        p.setPen(_pen(YELLOW, 8))
        p.drawLine(58, 34, 82, 62)
        p.drawLine(82, 34, 58, 62)

    @staticmethod
    def gear(p):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(DARK)
        for angle in range(0, 360, 45):
            p.save()
            p.translate(S / 2, S / 2)
            p.rotate(angle)
            p.drawRoundedRect(-9, -44, 18, 24, 5, 5)
            p.restore()
        p.setBrush(ACCENT)
        p.drawEllipse(24, 24, 48, 48)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        p.drawEllipse(38, 38, 20, 20)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

    @staticmethod
    def brain(p):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ACCENT)
        p.drawEllipse(14, 28, 44, 44)
        p.drawEllipse(38, 28, 44, 44)
        p.setPen(_pen(WHITE, 5))
        p.drawLine(48, 34, 48, 74)
        p.drawArc(20, 38, 16, 14, 0, 180 * 16)
        p.drawArc(60, 38, 16, 14, 0, 180 * 16)

    @staticmethod
    def chart(p):
        p.setPen(_pen(DARK, 6))
        p.drawLine(16, 14, 16, 82)
        p.drawLine(16, 82, 86, 82)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ACCENT)
        for x, h in ((26, 26), (48, 40), (70, 56)):
            p.drawRoundedRect(x, 82 - h, 14, h, 3, 3)

    @staticmethod
    def power(p):
        p.setPen(_pen(DARK, 8))
        p.drawArc(24, 22, 48, 48, 300 * 16, 300 * 16)
        p.setPen(_pen(ACCENT, 8))
        p.drawLine(48, 14, 48, 48)

    @staticmethod
    def reload(p):
        p.setPen(_pen(ACCENT, 8))
        p.drawArc(20, 20, 56, 56, 40 * 16, 290 * 16)
        from PyQt6.QtCore import QPoint
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(YELLOW)
        tip_x, tip_y = 48 + 28 * math.cos(math.radians(50)), 48 - 28 * math.sin(math.radians(50))
        p.drawPolygon(QPoint(int(tip_x) - 4, int(tip_y) - 14), QPoint(int(tip_x) + 14, int(tip_y) - 2),
                      QPoint(int(tip_x) - 2, int(tip_y) + 12))

    @staticmethod
    def trash(p):
        p.setPen(_pen(DARK, 6))
        p.drawLine(20, 26, 76, 26)
        p.drawLine(40, 26, 42, 18)
        p.drawLine(56, 18, 58, 26)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ACCENT)
        p.drawRoundedRect(26, 30, 44, 52, 6, 6)
        p.setPen(_pen(WHITE, 5))
        p.drawLine(40, 42, 40, 70)
        p.drawLine(56, 42, 56, 70)

    @staticmethod
    def shield(p):
        from PyQt6.QtGui import QPainterPath
        path = QPainterPath()
        path.moveTo(48, 10)
        path.lineTo(80, 22)
        path.lineTo(80, 46)
        path.cubicTo(80, 68, 66, 80, 48, 88)
        path.cubicTo(30, 80, 16, 68, 16, 46)
        path.lineTo(16, 22)
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ACCENT)
        p.drawPath(path)
        p.setPen(_pen(WHITE, 8))
        p.drawLine(34, 48, 44, 60)
        p.drawLine(44, 60, 64, 36)

    @staticmethod
    def eye(p):
        p.setPen(_pen(DARK, 6))
        p.setBrush(WHITE)
        p.drawEllipse(12, 28, 72, 42)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ACCENT)
        p.drawEllipse(38, 38, 20, 20)
        p.setBrush(DARK)
        p.drawEllipse(44, 44, 8, 8)

    @staticmethod
    def person(p):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ACCENT)
        p.drawEllipse(36, 14, 24, 24)
        p.drawEllipse(18, 46, 60, 44)

    @staticmethod
    def link(p):
        for cx in (38, 60):
            p.save()
            p.translate(cx, 48)
            p.rotate(45)
            p.setPen(_pen(DARK, 8))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(-22, -13, 44, 26, 13, 13)
            p.restore()
