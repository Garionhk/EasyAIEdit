"""Paint the area to change, straight onto the photo.

The mask is kept at the photo's own resolution, not the widget's, so what is
uploaded lines up pixel for pixel whatever size the window happens to be. It
is drawn over the photo as a translucent accent colour; exported, it is plain
black (keep) and white (change).
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from app.i18n import t
from app.ui import theme


class MaskCanvas(QWidget):
    """The photo with a paintable mask on top."""

    #: True once anything is painted, False after a clear.
    painted = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 240)
        self.setMouseTracking(True)
        self._photo = QPixmap()
        self._mask = QImage()
        self._brush = 40          # in photo pixels
        self._erasing = False
        self._last: QPointF | None = None
        self._hover: QPointF | None = None
        self.opacity = 0.5

    # -- state -------------------------------------------------------------
    def set_photo(self, path: str) -> None:
        """Show a new photo. The mask is cleared: it belonged to the old one."""
        self._photo = QPixmap(path) if path else QPixmap()
        if self._photo.isNull():
            self._mask = QImage()
        else:
            self._mask = QImage(self._photo.size(), QImage.Format_Grayscale8)
            self._mask.fill(0)
        self.painted.emit(False)
        self.update()

    def has_photo(self) -> bool:
        return not self._photo.isNull()

    def has_paint(self) -> bool:
        if self._mask.isNull():
            return False
        # A 1/8 scale copy is plenty to know whether anything is there.
        small = self._mask.scaled(max(1, self._mask.width() // 8),
                                  max(1, self._mask.height() // 8))
        bits = small.constBits()
        return any(bytes(bits))

    def set_brush_size(self, pixels: int) -> None:
        self._brush = max(2, int(pixels))
        self.update()

    def brush_size(self) -> int:
        return self._brush

    def set_erasing(self, erasing: bool) -> None:
        self._erasing = erasing

    def clear(self) -> None:
        if not self._mask.isNull():
            self._mask.fill(0)
            self.painted.emit(False)
            self.update()

    def invert(self) -> None:
        if not self._mask.isNull():
            self._mask.invertPixels()
            self.painted.emit(self.has_paint())
            self.update()

    def load_mask(self, path: str) -> bool:
        """Put back a mask saved earlier, if it fits this photo."""
        image = QImage(path)
        if image.isNull() or self._mask.isNull() or image.size() != self._mask.size():
            return False
        self._mask = image.convertToFormat(QImage.Format_Grayscale8)
        self.painted.emit(self.has_paint())
        self.update()
        return True

    def save_mask(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._mask.save(str(path), "PNG")
        return path

    # -- geometry ----------------------------------------------------------
    def _frame(self) -> QRectF:
        """Where the photo sits in the widget, scaled to fit."""
        if self._photo.isNull():
            return QRectF()
        pw, ph = self._photo.width(), self._photo.height()
        scale = min(self.width() / pw, self.height() / ph)
        w, h = pw * scale, ph * scale
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _to_photo(self, pos: QPointF) -> QPointF:
        frame = self._frame()
        scale = self._photo.width() / frame.width()
        return QPointF((pos.x() - frame.x()) * scale, (pos.y() - frame.y()) * scale)

    # -- painting ----------------------------------------------------------
    def _stroke(self, a: QPointF, b: QPointF) -> None:
        painter = QPainter(self._mask)
        painter.setRenderHint(QPainter.Antialiasing)
        colour = QColor(0, 0, 0) if self._erasing else QColor(255, 255, 255)
        painter.setPen(QPen(colour, self._brush, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if a == b:
            painter.setBrush(colour)
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(a, self._brush / 2, self._brush / 2)
        else:
            painter.drawLine(a, b)
        painter.end()

    def mousePressEvent(self, event) -> None:
        if self._photo.isNull() or event.button() not in (Qt.LeftButton, Qt.RightButton):
            return
        point = self._to_photo(event.position())
        # The right button always erases, whatever the tool is set to.
        self._erasing_before = self._erasing
        if event.button() == Qt.RightButton:
            self._erasing = True
        self._stroke(point, point)
        self._last = point
        self.update()

    def mouseMoveEvent(self, event) -> None:
        self._hover = event.position()
        if self._last is not None:
            point = self._to_photo(event.position())
            self._stroke(self._last, point)
            self._last = point
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._last is not None:
            self._last = None
            self._erasing = getattr(self, "_erasing_before", self._erasing)
            self.painted.emit(self.has_paint())

    def leaveEvent(self, event) -> None:
        self._hover = None
        self.update()

    def wheelEvent(self, event) -> None:
        """Ctrl + wheel changes the brush size, as in most paint programs."""
        if event.modifiers() & Qt.ControlModifier:
            step = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            self.set_brush_size(int(self._brush * step))
            event.accept()
        else:
            super().wheelEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.BG_INPUT))
        if self._photo.isNull():
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(self.rect(), Qt.AlignCenter,
                             t("Add a photo to paint on it"))
            return
        frame = self._frame()
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawPixmap(frame, self._photo, QRectF(self._photo.rect()))

        # The mask as a coloured layer: accent where white, clear where black.
        overlay = QImage(self._mask.size(), QImage.Format_ARGB32_Premultiplied)
        overlay.fill(QColor(theme.ACCENT))
        alpha = self._mask.copy()
        overlay.setAlphaChannel(alpha)
        painter.setOpacity(self.opacity)
        painter.drawImage(frame, overlay, QRectF(overlay.rect()))
        painter.setOpacity(1.0)

        if self._hover is not None and frame.contains(self._hover):
            radius = self._brush / 2 * frame.width() / self._photo.width()
            painter.setPen(QPen(QColor(255, 255, 255, 200), 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(self._hover, radius, radius)
