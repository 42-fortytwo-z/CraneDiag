"""Regenerate the Windows icons from CraneDiag's original crane and signal mark."""

import argparse
import struct
from pathlib import Path

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
ASSETS = Path(__file__).resolve().parents[1] / "src/cranediag/assets"
BRAND = ("#1F475B", "#0B1C2C", "#69E5D3")
SHORTCUTS = {
    "engineering": ("#254E8C", "#101D3A", "#82DFFF"),
    "service": ("#236758", "#102F38", "#A2F2C3"),
}


def draw(size, edition=None):
    upper, lower, accent = SHORTCUTS[edition] if edition else BRAND
    canvas = QImage(size, size, QImage.Format.Format_ARGB32)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 64, size / 64)

    surface = QLinearGradient(8, 0, 61, 64)
    surface.setColorAt(0, QColor(upper))
    surface.setColorAt(1, QColor(lower))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(surface)
    painter.drawRoundedRect(QRectF(1, 1, 62, 62), 14, 14)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    def stroke(color, width):
        return QPen(QColor(color), width, Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)

    painter.setPen(stroke("#F0F8FC", 4.6))
    boom = QPainterPath(QPointF(13, 37))
    boom.lineTo(30, 17)
    boom.lineTo(50, 17)
    painter.drawPath(boom)
    hook = QPainterPath(QPointF(46, 17))
    hook.lineTo(46, 28)
    hook.cubicTo(46, 33, 39, 33, 39, 29)
    painter.drawPath(hook)

    painter.setPen(stroke(accent, 4.4))
    signal = QPainterPath(QPointF(13, 48))
    signal.lineTo(23, 48)
    signal.lineTo(29, 40)
    if edition:
        signal.lineTo(35, 52)
    else:
        signal.lineTo(36, 53)
        signal.lineTo(42, 47)
        signal.lineTo(51, 47)
    painter.drawPath(signal)

    if edition:
        painter.setPen(stroke(lower, 2.2))
        painter.setBrush(QColor(accent))
        painter.drawRoundedRect(QRectF(39, 38, 22, 22), 6, 6)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(stroke(lower, 3.4))
        mark = QPainterPath()
        if edition == "engineering":
            mark.moveTo(48, 45)
            mark.lineTo(44, 49)
            mark.lineTo(48, 53)
            mark.moveTo(52, 45)
            mark.lineTo(56, 49)
            mark.lineTo(52, 53)
        else:
            mark.moveTo(44.5, 49)
            mark.lineTo(48.5, 53)
            mark.lineTo(55.5, 45)
        painter.drawPath(mark)
    painter.end()
    return canvas


def png(canvas):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not canvas.save(buffer, "PNG"):
        raise RuntimeError("Could not encode icon artwork")
    return bytes(data)


def write_icon(path, edition=None):
    offset = 6 + 16 * len(SIZES)
    header = bytearray(struct.pack("<HHH", 0, 1, len(SIZES)))
    images = []
    for size in SIZES:
        data = png(draw(size, edition))
        dimension = size % 256
        header.extend(struct.pack("<BBBBHHII", dimension, dimension, 0, 0, 1, 32, len(data), offset))
        images.append(data)
        offset += len(data)
    path.write_bytes(b"".join((header, *images)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shortcuts-only", action="store_true")
    args = parser.parse_args()
    ASSETS.mkdir(exist_ok=True)
    if not args.shortcuts_only:
        write_icon(ASSETS / "cranediag.ico")
    for edition in SHORTCUTS:
        write_icon(ASSETS / f"cranediag-{edition}.ico", edition)


if __name__ == "__main__":
    main()
