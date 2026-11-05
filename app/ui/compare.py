"""The result, beside or over the picture it came from.

:class:`CompareView` puts the two on top of each other with a divider you drag:
left of it is the original, right of it the edit. For an edit that kept the
original pixels, sweeping it shows exactly what changed and nothing else.

:class:`ResultStrip` is the row of everything made on this page, newest first.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QListView, QListWidget, QListWidgetItem, QWidget

from app.i18n import t
from app.ui import theme


class CompareView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 240)
        self.setMouseTracking(True)
        self._before = QPixmap()
        self._after = QPixmap()
        self._split = 0.5
        self._message = t("Your result will appear here")

    def set_pair(self, before: str | Path | None, after: str | Path | None) -> None:
        self._before = QPixmap(str(before)) if before else QPixmap()
        self._after = QPixmap(str(after)) if after else QPixmap()
        # A sheet or an outpaint has a different shape from what it came
        # from; stretching the original over it would compare nothing.
        if not self._before.isNull() and not self._after.isNull():
            ratio_before = self._before.width() / self._before.height()
            ratio_after = self._after.width() / self._after.height()
            if abs(ratio_before - ratio_after) > 0.02 * ratio_after:
                self._before = QPixmap()
        self._split = 0.5
        self.update()

    def show_bytes(self, data: bytes) -> None:
        """A live preview while the edit runs: shown whole, no divider."""
        pix = QPixmap()
        if pix.loadFromData(data):
            self._after = pix
            self._before = QPixmap()
            self.update()

    def set_message(self, text: str) -> None:
        self._message = text
        self._before = QPixmap()
        self._after = QPixmap()
        self.update()

    def _frame(self, pix: QPixmap) -> QRectF:
        scale = min(self.width() / pix.width(), self.height() / pix.height())
        w, h = pix.width() * scale, pix.height() * scale
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def mousePressEvent(self, event) -> None:
        self._drag(event.position().x())

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.LeftButton:
            self._drag(event.position().x())

    def _drag(self, x: float) -> None:
        if self._after.isNull() or self._before.isNull():
            return
        frame = self._frame(self._after)
        self._split = min(1.0, max(0.0, (x - frame.x()) / max(1.0, frame.width())))
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.BG_INPUT))
        if self._after.isNull():
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self._message)
            return
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        frame = self._frame(self._after)
        painter.drawPixmap(frame, self._after, QRectF(self._after.rect()))
        if self._before.isNull():
            return

        # The original, stretched to the result's frame so a restore that
        # doubled the size still lines up, clipped to the left of the divider.
        cut = frame.x() + frame.width() * self._split
        painter.save()
        painter.setClipRect(QRectF(frame.x(), frame.y(), cut - frame.x(), frame.height()))
        painter.drawPixmap(frame, self._before, QRectF(self._before.rect()))
        painter.restore()

        painter.setPen(QPen(QColor(theme.ACCENT), 2))
        painter.drawLine(int(cut), int(frame.top()), int(cut), int(frame.bottom()))
        painter.setPen(QColor(theme.TEXT))
        painter.drawText(QRectF(frame.x() + 8, frame.y() + 6, 120, 20),
                         Qt.AlignLeft, t("Before"))
        painter.drawText(QRectF(frame.right() - 128, frame.y() + 6, 120, 20),
                         Qt.AlignRight, t("After"))


class ResultStrip(QListWidget):
    """Thumbnails of this page's results. Clicking one shows it."""

    chosen = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListView.IconMode)
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(False)
        self.setIconSize(QSize(84, 84))
        self.setFixedHeight(112)
        self.setMovement(QListView.Static)
        self.setHorizontalScrollMode(QListView.ScrollPerPixel)
        self.currentItemChanged.connect(self._on_current)

    def add(self, path: str | Path, select: bool = True) -> None:
        path = str(path)
        pix = QPixmap(path)
        icon = QIcon(pix.scaled(84, 84, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        item = QListWidgetItem(icon, "")
        item.setToolTip(Path(path).name)
        item.setData(Qt.UserRole, path)
        self.insertItem(0, item)
        if select:
            self.setCurrentItem(item)

    def current_path(self) -> str:
        item = self.currentItem()
        return item.data(Qt.UserRole) if item else ""

    def _on_current(self, item, _previous) -> None:
        if item:
            self.chosen.emit(item.data(Qt.UserRole))
