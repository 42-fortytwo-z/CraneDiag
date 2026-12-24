"""R&D-only UI resources. All icons come from the application or Windows Fluent library."""
from pathlib import Path

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QIcon, QPainter, QPixmap, QColor, QFont, QFontInfo, QRawFont
from PySide6.QtWidgets import QWidget, QSizePolicy, QStyledItemDelegate, QStyle

from .desktop_style import palette, stylesheet, icon

ART = Path(__file__).with_name("assets") / "rd-crane.png"


def colors(name):
    base = palette(name).copy()
    if name == "dark":
        base.update(bg="#131518", panel="#1c1f23", inset="#24282e", ink="#f5f6f8", muted="#c1c6cd",
                    placeholder="#abb1ba", edge="#41464e", selected="#4d252c", line="#ff8088",
                    hero="#252a30", tag="#353a41", graph="#16191c", alert="#ff858c",
                    accent_text="#ff939a", focus="#ff727c", danger_bg="#492328", arrow="#ff858c")
    else:
        base.update(bg="#f5f6f7", panel="#ffffff", inset="#fafafa", ink="#111316", muted="#50565e",
                    placeholder="#62666e", edge="#d9dade", selected="#fce8e9", line="#c41020",
                    hero="#f7f8fa", tag="#eef0f2", graph="#fafafa", alert="#c50f20",
                    accent_text="#b70e1c", focus="#ce1323", danger_bg="#ffecef", arrow="#d30f21")
    base.update(rail="#111316", railink="#f8f8f9", railaccent="#e8182c", railactive="#25272b",
                railhover="#303339", accent="#c30d1b", accent2="#ab0714")
    return base


# Native glyphs keep the same line weight on Windows 10 and 11. Fallbacks
# use the bundled CraneDiag icon set on machines without the Fluent font.
def symbol(code, color, fallback="report"):
    for family in ("Segoe Fluent Icons", "Segoe MDL2 Assets"):
        font = QFont(family)
        font.setPixelSize(48)
        if QFontInfo(font).family() != family:
            continue
        raw = QRawFont.fromFont(font)
        if not raw.isValid() or not raw.supportsCharacter(code):
            continue
        points = raw.glyphIndexesForString(chr(code))
        path = raw.pathForGlyph(points[0])
        bounds = path.boundingRect()
        if bounds.isEmpty():
            continue
        pix = QPixmap(96, 96)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(48, 48)
        scale = 86 / max(bounds.height(), bounds.width())
        painter.scale(scale, scale)
        painter.translate(-bounds.center())
        painter.fillPath(path, QColor(color))
        painter.end()
        return QIcon(pix)
    return icon(fallback, color)


class Crane(QWidget):
    """A generic product illustration. It doesn't encode component locations."""
    def __init__(self):
        super().__init__()
        self.image = QPixmap(str(ART))
        self.setMinimumHeight(74)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.setToolTip("起重机外观示意图，部件位置以对应车型实车资料为准。")
        self.setAccessibleName("起重机外观示意图")
        self.dark = False

    def paintEvent(self, event):
        if self.image.isNull():
            return
        source = QRectF(self.image.rect())
        size = source.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        rect = QRectF(0, 0, size.width(), size.height())
        rect.moveCenter(QRectF(self.rect()).center())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.dark:
            painter.setOpacity(.82)
        painter.drawPixmap(rect, self.image, source)
        painter.end()


class FaultRows(QStyledItemDelegate):
    """One accessible two-line row per event with exact time in the second line."""
    def __init__(self, lab):
        super().__init__(lab.table)
        self.lab = lab

    def paint(self, painter, option, index):
        event = self.lab.visible[index.row()]
        p = self.lab.theme
        rect = option.rect
        chosen = option.state & QStyle.StateFlag.State_Selected
        painter.save()
        painter.setClipRect(rect)
        if chosen:
            painter.fillRect(rect, QColor(p["selected"]))
            painter.fillRect(rect.left(), rect.top(), 5, rect.height(), QColor(p["railaccent"]))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(rect, QColor(p["tag"]))
        pad = max(13, rect.width() // 15)
        painter.setPen(QColor(p["edge"]))
        painter.drawLine(rect.left()+pad, rect.bottom(), rect.right()-pad, rect.bottom())
        height = rect.height()
        font = QFont(option.font)
        font.setPixelSize(max(14, min(23, height//5+2)))
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor(p["ink"]))
        title = rect.adjusted(pad, max(4, height//7), -pad-15, -height//2)
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(title, flags, painter.fontMetrics().elidedText(
            event.name.replace('底盘附件系统', '').replace('继电器故障状态 · ', '继电器').replace('BMS · ', 'BMS '),
            Qt.TextElideMode.ElideRight, title.width()))
        font.setPixelSize(max(12, min(19, height//6+2)))
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(p["ink"] if chosen else p["muted"]))
        painter.drawText(rect.adjusted(pad, height//2, -pad, -max(4, height//7)), flags, self.lab.stamp(event))
        self.lab.next_icon.paint(painter, rect.right()-pad-5, rect.center().y()-6, 12, 12)
        painter.restore()


STYLE = """
QWidget { font-family:"Segoe UI","Microsoft YaHei UI","Microsoft YaHei"; }
QDialog, QMessageBox, QMenu, QToolTip { background:%(panel)s; color:%(ink)s; }
QMenu, QToolTip { padding:6px; border:1px solid %(edge)s; }
QMenu::item { padding:6px 14px; }
QMenu::item:selected { background:%(selected)s; }
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextBrowser {
    background:%(panel)s; color:%(ink)s; selection-background-color:%(accent)s;
    selection-color:white; border-radius:5px; border:1px solid %(edge)s; padding:5px 8px; min-height:22px; }
QComboBox:disabled, QLineEdit:disabled { color:%(muted)s; background:%(inset)s; }
QComboBox::drop-down { border:none; width:22px; }
QComboBox { padding-right:18px; }
QPushButton { border-radius:5px; padding:6px 10px; }
QPushButton:focus, QLineEdit:focus, QComboBox:focus { border:1px solid %(focus)s; }
QPushButton[primary="true"]:focus { border:1px solid %(alert)s; }
QFrame#Nav { border-radius:0; background:%(rail)s; }
QPushButton[nav="true"] { padding:0; border-radius:0; border:0; border-left:4px solid transparent;
                           border-right:4px solid transparent; text-align:center; min-height:29px; }
QPushButton[nav="true"]:checked { background:%(railactive)s; border-left-color:%(railaccent)s; }
QPushButton[nav="true"]:focus { border-color:transparent; background:%(railhover)s; }
QPushButton[nav="true"]:checked:focus { border-left-color:%(railaccent)s; }
QFrame#RdHeader { background:%(panel)s; border:0; border-bottom:1px solid %(edge)s; }
QLabel#Wordmark { font-size:22px; font-weight:800; }
QLabel#RdEdition { color:%(muted)s; font-size:14px; }
QLabel#Title { font-size:23px; font-weight:700; }
QFrame#RdHeader QPushButton { background:transparent; border:1px solid transparent; font-size:14px; padding:6px 9px; }
QFrame#RdHeader QPushButton:hover, QFrame#RdHeader QPushButton:focus { background:%(inset)s; border-color:%(edge)s; }
QFrame#RdHeader QComboBox { background:%(inset)s; font-size:14px; font-weight:600; }
QFrame#RdHeader[small="true"] QPushButton { padding:5px 6px; font-size:13px; }
QFrame#RdHeader[small="true"] QLabel#Title { font-size:19px; }
QFrame#RdHeader[small="true"] QLabel#Wordmark { font-size:18px; }
QFrame#Divider { background:%(edge)s; border:0; }
QFrame#Workspace[framed="true"], QFrame#Card, QFrame#Metric, QFrame#ResultHero { border-radius:6px; }
QFrame#FaultPanel { background:%(inset)s; border-right:1px solid %(edge)s; }
QLabel#Records { font-size:20px; font-weight:700; }
QComboBox#Kinds { background:transparent; padding:2px 16px 2px 5px; font-size:12px; }
QLineEdit#Query { font-size:14px; padding:7px 8px; }
QTableView#EventList, QTableView#EventList:focus { background:%(inset)s; border:0; border-radius:0; }
QTableView#EventList QScrollBar:vertical { width:6px; }
QFrame#Evidence, QScrollArea#EvidenceScroll { background:%(panel)s; border:0; }
QLabel#RdMeta { color:%(muted)s; font-size:13px; }
QLabel#TimeValue { font-family:"Consolas","Segoe UI"; font-size:20px; font-weight:700; background:%(inset)s;
                    border-radius:4px; border:1px solid %(edge)s; padding:4px 9px; }
QLabel#TimeGap { padding:0px 8px; font-size:17px; color:%(alert)s; font-weight:700; }
QLabel#TimeCaption { font-size:14px; font-weight:600; }
QFrame#TimeRule { background:%(arrow)s; }
QLabel#EvidenceName, QLabel#EvidenceValue { font-size:14px; border-bottom:1px solid %(edge)s; padding:4px 3px; }
QLabel#EvidenceName { font-weight:600; }
QFrame#Evidence QPushButton { font-size:15px; padding:10px 18px; font-weight:600; }
QFrame#Evidence[compact="true"] QPushButton { font-size:13px; padding:6px 10px; }
QFrame#Evidence[compact="true"] QLabel#TimeValue { font-size:16px; padding:3px 5px; }
QFrame#Evidence[compact="true"] QLabel#TimeGap { font-size:14px; }
QFrame#Evidence[compact="true"] QLabel#EvidenceName,
QFrame#Evidence[compact="true"] QLabel#EvidenceValue { font-size:13px; padding:2px; }
QLabel#RawFrame { background:%(inset)s; color:%(ink)s; border:1px solid %(edge)s; padding:6px 9px; border-radius:5px; }
QFrame#StatusBar { background:%(panel)s; border:0; border-top:1px solid %(edge)s; border-radius:0; }
QFrame#StatusBar[guide="true"] { background:#23262b; border-radius:7px; border:1px solid #34383d; }
QFrame#StatusBar[guide="true"] QLabel { color:#f8f9fb; }
QFrame#StatusBar[guide="true"] QLabel { font-size:14px; }
QFrame#Evidence QPushButton#GuideTitle, QFrame#Evidence QPushButton#GuideClose { color:white; background:transparent; border:none;
                                               font-size:14px; padding:0; text-align:left; }
QPushButton#GuideTitle:hover, QPushButton#GuideClose:hover { background:#393f46; }
QScrollBar::handle { background:%(edge)s; }
QProgressBar::chunk { background:%(accent)s; }
QFrame#RdHeader[wide="true"] QLabel#Wordmark { font-size:28px; }
QFrame#RdHeader[wide="true"] QLabel#Title { font-size:30px; }
QFrame#RdHeader[wide="true"] QLabel#RdEdition { font-size:18px; }
QFrame#RdHeader[wide="true"] QComboBox { font-size:18px; min-height:32px; padding-left:12px; padding-right:32px; }
QFrame#RdHeader[wide="true"] QPushButton { font-size:18px; }
QFrame#FaultPanel[large="true"] QLineEdit#Query { font-size:17px; min-height:30px; }
QFrame#FaultPanel[large="true"] QComboBox#Kinds { font-size:15px; }
QFrame#Evidence[large="true"] QLabel#TimeCaption { font-size:19px; }
QFrame#Evidence[large="true"] QLabel#TimeValue { font-size:27px; padding:5px 15px; }
QFrame#Evidence[large="true"] QLabel#TimeGap { font-size:23px; padding:0 9px; }
QFrame#Evidence[large="true"] QLabel#RdMeta { font-size:17px; }
QFrame#Evidence[large="true"] QLabel#EvidenceName,
QFrame#Evidence[large="true"] QLabel#EvidenceValue { font-size:19px; }
QFrame#Evidence[large="true"] QPushButton { font-size:20px; padding:14px 24px; }
QFrame#Evidence[large="true"] QPushButton#GuideTitle { font-size:19px; padding:1px; }
QFrame#Evidence[large="true"] QPushButton#GuideClose { padding:0; }
QFrame#Evidence[large="true"] QFrame#StatusBar QLabel { font-size:17px; }
QFrame#Evidence[large="true"] QFrame#StatusBar { padding:12px 10px; }
QFrame#Evidence[large="true"] QLabel#EvidenceName,
QFrame#Evidence[large="true"] QLabel#EvidenceValue { padding:11px 4px; }
QSlider::groove:horizontal { height:4px; background:%(edge)s; }
QSlider::sub-page:horizontal { background:%(accent)s; }
QSlider::handle:horizontal { width:14px; height:14px; margin:-5px 0; background:%(alert)s; border-radius:7px; }

"""


def sheet(name):
    old = palette(name)
    p = colors(name)
    base = stylesheet(name)
    for key, tone in old.items():
        base = base.replace(tone, p[key])
    return base + STYLE % p
