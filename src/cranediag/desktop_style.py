"""Theme tokens and restrained stroke icons shared by both desktop editions."""
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

APP_ICON = Path(__file__).with_name("assets") / "cranediag.ico"

PALETTES = {
    "light": dict(bg="#edf2f6", panel="#ffffff", inset="#f4f7fa", ink="#10283d",
                  muted="#486177", placeholder="#526a7f", edge="#d3dfe8", accent="#006667", accent2="#005052",
                  selected="#d9efec", rail="#101f30", railink="#d6e3ee", railmute="#9ab0c4",
                  railactive="#223c4e", railhover="#1b3043", railaccent="#64e3d2",
                  hero="#eaf5f4", tag="#e1eaf0", accent_text="#075e60",
                  graph="#f8fbfd", line="#087f85", alert="#a13b26", danger_bg="#fce7e1",
                  warning="#795009", warning_bg="#ffefcc", focus="#008286"),
    "dark": dict(bg="#0c1722", panel="#142334", inset="#192c3f", ink="#eff6fe",
                 muted="#afc3d6", placeholder="#95adc1", edge="#334d61", accent="#086668", accent2="#087578",
                 selected="#244f52", rail="#09131f", railink="#dce9f3", railmute="#9fb5c8",
                 railactive="#203a4a", railhover="#172b3b", railaccent="#71e3d3",
                 hero="#142e39", tag="#2b4155", accent_text="#81e6d7",
                 graph="#122134", line="#66ded3", alert="#ffb39b", danger_bg="#502d2c",
                 warning="#ffdb8f", warning_bg="#4b3b22", focus="#69cfc8"),
}


def palette(name):
    return PALETTES[name]


def stylesheet(name):
    p = palette(name)
    return """
QMainWindow, QWidget#Shell, QDialog#VehicleCatalog { background:%(bg)s; }
QWidget { color:%(ink)s; font-family:"Segoe UI","Microsoft YaHei","Noto Sans CJK SC"; font-size:13px; }
QLabel { background:transparent; }
QLabel[muted="true"] { color:%(muted)s; }
QLabel#Title { font-size:29px; font-weight:700; }
QLabel#Headline { font-size:25px; font-weight:700; }
QLabel#MetricValue { font-size:24px; font-weight:700; }
QLabel#Subhead { font-size:16px; font-weight:700; }
QLabel#Kicker { font-size:11px; font-weight:600; color:%(muted)s; }
QFrame#ModeBadge { border:1px solid %(edge)s; background:%(panel)s; border-radius:8px; }
QFrame#ModeBadge QLabel { color:%(muted)s; font-size:12px; font-weight:600; }
QLabel#ResultState { color:%(muted)s; background:%(tag)s; border-radius:5px;
                     font-size:12px; font-weight:700; padding:4px 9px; }
QLabel#ResultState[tone="working"], QLabel#ResultState[tone="clear"] {
    background:%(selected)s; color:%(accent_text)s; }
QLabel#ResultState[tone="triggered"], QLabel#ResultState[tone="error"] {
    background:%(danger_bg)s; color:%(alert)s; }
QLabel#ResultState[tone="unknown"] { background:%(warning_bg)s; color:%(warning)s; }
QFrame#Nav { background:%(rail)s; border-radius:14px; }
QFrame#Nav QLabel { color:%(railink)s; }
QFrame#Nav QLabel[muted="true"] { color:%(railmute)s; }
QLabel#Brand { font-size:18px; font-weight:700; }
QLabel#Edition, QLabel#NavSection, QLabel#Build { font-size:11px; }
QLabel#NavSection { font-weight:600; padding:0px 8px; }
QFrame#Card, QFrame#Workspace[framed="true"] {
    background:%(panel)s; border:1px solid %(edge)s; border-radius:12px; }
QFrame#ResultHero { background:%(hero)s; border:1px solid %(edge)s; border-radius:10px; }
QFrame#Metric { background:%(inset)s; border:1px solid %(edge)s; border-radius:9px; }
QFrame#StatusBar { background:%(inset)s; border:1px solid %(edge)s; border-radius:8px; }
QLineEdit, QComboBox, QSpinBox#ServiceChannel { background:%(inset)s; border:1px solid %(edge)s; border-radius:7px;
                       padding:6px 8px; min-height:22px; selection-background-color:%(selected)s; }
QLineEdit { placeholder-text-color:%(placeholder)s; }
QComboBox QAbstractItemView { background:%(panel)s; selection-background-color:%(selected)s;
                             selection-color:%(ink)s; border:1px solid %(edge)s; }
QCheckBox::indicator:unchecked { width:14px; height:14px; border:1px solid %(placeholder)s;
                                 border-radius:3px; background:%(inset)s; }
QCheckBox::indicator:unchecked:hover, QCheckBox::indicator:unchecked:focus { border-color:%(focus)s; }
QPushButton { background:%(panel)s; border:1px solid %(edge)s; border-radius:8px;
              padding:7px 10px; min-height:20px; font-weight:600; }
QPushButton:hover { background:%(inset)s; border-color:%(focus)s; }
QPushButton:pressed { background:%(selected)s; border-color:%(focus)s; }
QPushButton:disabled { color:%(muted)s; background:%(inset)s; font-weight:400; }
QPushButton[primary="true"] { background:%(accent)s; border-color:%(accent)s; color:white; }
QPushButton[primary="true"]:hover { background:%(accent2)s; }
QPushButton[primary="true"]:focus { border:2px solid %(railaccent)s; }
QPushButton[primary="true"]:disabled { color:%(muted)s; background:%(inset)s; border-color:%(edge)s; }
QPushButton[nav="true"] { text-align:left; padding:7px 9px; background:transparent;
                          color:%(railink)s; border:1px solid transparent; border-left:3px solid transparent;
                          border-radius:6px; min-height:22px; }
QPushButton[nav="true"]:hover { background:%(railhover)s; }
QPushButton[nav="true"]:checked { background:%(railactive)s; color:white;
                                  border-left-color:%(railaccent)s; }
QPushButton[nav="true"]:focus { border-color:%(railaccent)s; }
QPushButton:focus, QLineEdit:focus, QComboBox:focus, QTableView:focus,
QSpinBox#ServiceChannel:focus { border:2px solid %(focus)s; }
QTableView { background:%(panel)s; alternate-background-color:%(inset)s; border:1px solid %(edge)s;
             border-radius:8px; gridline-color:%(edge)s; selection-background-color:%(selected)s;
             selection-color:%(ink)s; outline:0; }
QHeaderView::section { background:%(inset)s; color:%(muted)s; border:0; padding:8px; font-weight:600; }
QTabWidget::pane { border:0; }
QTabWidget#FrameWorkspace QTabBar::tab, QTabBar#VehicleTabs::tab, QTabWidget#ServiceResults QTabBar::tab {
    background:%(inset)s; color:%(muted)s;
    border:1px solid %(edge)s; border-radius:6px; padding:7px 13px; margin-right:5px; font-weight:600; }
QTabWidget#FrameWorkspace QTabBar::tab:selected, QTabBar#VehicleTabs::tab:selected,
QTabWidget#ServiceResults QTabBar::tab:selected {
    background:%(selected)s; color:%(accent_text)s; border-color:%(focus)s; }
QTabWidget#FrameWorkspace QTabBar::tab:hover, QTabBar#VehicleTabs::tab:hover,
QTabWidget#ServiceResults QTabBar::tab:hover { border-color:%(focus)s; }
QPlainTextEdit { background:%(inset)s; border:1px solid %(edge)s; border-radius:7px; padding:6px; }
QScrollBar { background:%(inset)s; border:0; border-radius:4px; }
QScrollBar:vertical { width:9px; }
QScrollBar:horizontal { height:9px; }
QScrollBar::handle { background:%(edge)s; border-radius:4px; min-height:24px; min-width:24px; }
QScrollBar::handle:hover { background:%(muted)s; }
QScrollBar::add-line, QScrollBar::sub-line { height:0; width:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:transparent; }
QProgressBar { border:0; background:%(inset)s; }
QProgressBar::chunk { background:%(accent)s; }
""" % p


def glyph(kind, color):
    canvas = QPixmap(40, 40)
    canvas.fill(Qt.GlobalColor.transparent)
    pen = QPen(QColor(color))
    pen.setWidthF(1.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p = QPainter(canvas)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(2, 2)
    p.setPen(pen)

    def lines(*pts):
        for a, b in zip(pts, pts[1:]):
            p.drawLine(QPointF(*a), QPointF(*b))

    if kind == "overview":
        for x in (3, 11):
            for y in (3, 11):
                p.drawRoundedRect(QRectF(x, y, 5, 5), 1, 1)
    elif kind == "signals":
        lines((2, 11), (5, 11), (8, 5), (11, 15), (14, 8), (18, 8))
    elif kind == "model":
        p.drawRoundedRect(QRectF(2, 3, 16, 14), 2, 2)
        lines((8, 7), (13, 10), (8, 13), (8, 7))
    elif kind == "frames":
        for y in (5, 10, 15):
            lines((3, y), (4, y))
            lines((7, y), (17, y))
    elif kind == "capture":
        p.drawEllipse(QRectF(2.5, 2.5, 15, 15))
        p.setBrush(QColor(color))
        p.drawEllipse(QRectF(7.5, 7.5, 5, 5))
    elif kind == "dm1":
        p.drawRoundedRect(QRectF(3, 3, 14, 14), 3, 3)
        lines((8, 7), (5.5, 10), (8, 13))
        lines((12, 7), (14.5, 10), (12, 13))
    elif kind == "evidence":
        p.drawEllipse(QRectF(3, 3, 10, 10))
        lines((12, 12), (17, 17))
        lines((6, 8), (8, 10), (11, 6))
    elif kind == "report":
        lines((5, 2), (12, 2), (16, 6), (16, 18), (5, 18), (5, 2))
        lines((12, 2), (12, 6), (16, 6))
        lines((8, 10), (13, 10))
        lines((8, 14), (13, 14))
    elif kind == "folder":
        lines((2, 15), (2, 5), (8, 5), (10, 7), (18, 7), (17, 15), (2, 15))
    elif kind == "run":
        lines((6, 3.5), (16, 10), (6, 16.5), (6, 3.5))
    elif kind == "stop":
        p.drawRoundedRect(QRectF(5, 5, 10, 10), 1.5, 1.5)
    elif kind == "download":
        lines((10, 2.5), (10, 12))
        lines((6.5, 8.5), (10, 12), (13.5, 8.5))
        lines((3, 12), (3, 17), (17, 17), (17, 12))
    elif kind == "open":
        lines((10, 4), (4, 4), (4, 16), (16, 16), (16, 10))
        lines((10, 10), (16.5, 3.5), (12.5, 3.5))
        lines((16.5, 3.5), (16.5, 7.5))
    elif kind == "demo":
        p.drawRoundedRect(QRectF(3, 3, 14, 14), 3, 3)
        lines((6, 11), (8, 11), (10, 7), (12, 13), (14, 13))
    elif kind == "sun":
        p.drawEllipse(QRectF(6, 6, 8, 8))
        for a, b in (
            ((10, 1.5), (10, 3.5)), ((1.5, 10), (3.5, 10)), ((16.5, 10), (18.5, 10)), ((10, 16.5), (10, 18.5)),
            ((4, 4), (5.4, 5.4)), ((14.6, 14.6), (16, 16)), ((4, 16), (5.4, 14.6)), ((16, 4), (14.6, 5.4)),
        ):
            lines(a, b)
    elif kind == "moon":
        moon = QPainterPath(QPointF(9, 2.8))
        moon.cubicTo(3.5, 3.9, 1.6, 10.2, 4.8, 14.4)
        moon.cubicTo(8, 18.6, 15.2, 18.2, 17, 12.4)
        moon.cubicTo(11.9, 14.3, 6.6, 8.3, 9, 2.8)
        p.drawPath(moon)
    elif kind == "clock":
        p.drawEllipse(QRectF(2.7, 2.7, 14.6, 14.6))
        lines((10, 5.8), (10, 10), (13.5, 11.8))
    elif kind == "offline":
        p.setBrush(QColor(color))
        p.drawEllipse(QRectF(6.5, 6.5, 7, 7))
    p.end()
    canvas.setDevicePixelRatio(2)
    return canvas


def icon(kind, color, *, disabled=None, active=None):
    result = QIcon(glyph(kind, color))
    if disabled:
        result.addPixmap(glyph(kind, disabled), QIcon.Mode.Disabled)
    if active:
        result.addPixmap(glyph(kind, active), QIcon.Mode.Normal, QIcon.State.On)
    return result
