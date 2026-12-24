"""Independent R&D desktop. The engineering executable has one user interface."""
import ctypes
from pathlib import Path
import sys

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QTabWidget, QTextBrowser, QVBoxLayout, QWidget,
)

from .desktop import MainWindow
from .desktop_style import APP_ICON, icon
from .rd_style import colors as palette, sheet, symbol
from .editions import resource_root
from .rd_capture import LabCapture
from .rd_page import FaultLab

ROOT = resource_root()
HELP = """# 研发版 · 从报文定位故障

1. **选择车型。** 26 款与 27 款 50T 增程的资料分开使用。点击侧栏底部的“车型资料”查故障码，进入“离线协议”可配置 DBC。请仅在本机导入获准使用的资料。
2. **打开报文。** 拖入一个 ASC 或 BLF 文件，或在“故障诊断”中打开。一个文件最多 512 MiB。也可以试跑 合成样例，核对当前和历史报码。
3. **核对证据。** 当前报码、故障信号、历史报码和现象线索分开列出。选择列表项后点击帧号，查看原始字节和时间。分组计数和线索数量均不代表独立故障次数。
4. **导出报告。** 故障诊断页的“导出报告”保存本次故障、原始帧索引和时间。规则诊断及对应证据和报告另用专属配置，默认提供合成样例。

## 时间含义

有可靠时间基准时按北京时间显示到毫秒。ASC 无时区时按北京时间解读，缺少日期时仅展示距首帧的秒数。历史报码时间是本次收到 DM2 的时刻。

## 采集与限制

在“报文采集”中识别 CAN 盒，确认接线、通道和波特率。通过“报文保存设置”设置 BLF、ASC、双格式、命名及分段。分段副本另占空间，整段报文保留。硬件采集停止后自动分析。PCAN 或 TSMaster 设备需要对应的本机驱动。

公开版不附带实车资料。未见报码不能用于排除故障。"""


class ResearchWindow(LabCapture, MainWindow):
    def __init__(self, settings, *, store=None):
        if settings is not None:
            for year in ("26", "27"):
                key = f"vehicles/{year}/profile"
                path = Path(settings.value(key, "", type=str))
                if path.name == "demo" and path.parent.parent.name.startswith("_MEI") and not path.exists():
                    settings.remove(key)
            if not settings.contains("vehicle"):
                settings.setValue("vehicle", "27")
        super().__init__(ROOT / "profiles/demo", settings=settings, vehicle_store=store)
        self.setWindowTitle("CraneDiag 研发版  |  50T 增程  ·  公开源码版")
        self.setWindowIcon(QIcon(str(APP_ICON.with_name("cranediag-service.ico"))))
        self.brand_icon.setPixmap(self.windowIcon().pixmap(QSize(40, 40), self.devicePixelRatioF()))
        self.setAcceptDrops(True)
        self.lab = FaultLab(self)
        self.add_page("clock", "故障诊断", self.lab)
        self.nav_layout.insertWidget(3, self.navigation["clock"][0])
        self.navigation["overview"][0].setText("规则诊断")
        self.navigation["evidence"][0].setText("规则证据")
        self.navigation["report"][0].setText("规则报告")
        self.run_button.setText("运行配置规则")
        self.help_button = QPushButton("使用帮助")
        self.help_button.clicked.connect(self.help)
        self.build_shell()
        self.frame_workspace.currentChanged.connect(lambda: self.sync_navigation(self.tabs.currentIndex()))
        self.set_theme(self.theme_name)
        self.refresh_buttons()
        self.go("clock")
        self.status.setText("左侧图标悬停可查看名称。侧栏底部可查车型资料，按 F1 打开帮助。")
        self.lab.pick.setFocus()

    def build_shell(self):
        self.setMinimumSize(920, 540)
        root = self.centralWidget().layout()
        root.setSpacing(0)
        root.setContentsMargins(0, 0, 0, 0)
        self.rail = self.nav_layout.parentWidget()
        self.stage = root.itemAt(1).widget().layout()
        self.stage.setContentsMargins(0, 0, 0, 0)
        self.stage.setSpacing(0)
        self.body = self.stage.itemAt(1).layout()
        self.footer = self.status.parentWidget()
        self.mode_dot.parentWidget().hide()
        self.stage.removeItem(self.app_bar)
        self.header = QFrame(objectName="RdHeader")
        self.stage.insertWidget(0, self.header)
        self.app_bar = bar = QHBoxLayout(self.header)
        self.wordmark = QLabel("CraneDiag", objectName="Wordmark")
        self.edition_tag = QLabel("研发版", objectName="RdEdition")
        self.help_button.setShortcut("F1")
        self.help_button.setToolTip("使用帮助  (F1)")
        for item in (self.wordmark, self.edition_tag, self.divider(), self.heading,
                     self.vehicle_choice, self.lab.pick, self.lab.export, self.lab.cancel):
            bar.addWidget(item)
        bar.addStretch(1)
        for item in (self.help_button, self.divider(), self.theme_button):
            bar.addWidget(item)
        nav = self.nav_layout
        for caption in self.rail.findChildren(QLabel):
            if caption != self.brand_icon:
                caption.hide()
        while nav.count():
            nav.takeAt(0)
        nav.setContentsMargins(0, 10, 0, 10)
        nav.setSpacing(1)
        nav.addWidget(self.brand_icon, alignment=Qt.AlignmentFlag.AlignHCenter)
        nav.addSpacing(14)
        self.rail_buttons = []
        for n, key in enumerate(("clock", "frames", "dm1", "capture", "overview",
                                 "evidence", "signals", "report"), 1):
            btn, _ = self.navigation[key]
            btn.setAccessibleName(btn.text())
            btn.setToolTip(f"{btn.text()}   Alt+{n}")
            btn.setText("")
            btn.setShortcut(f"Alt+{n}")
            if n == 5:
                nav.addSpacing(12)
            nav.addWidget(btn, 1)
            self.rail_buttons.append(btn)
        nav.addStretch(0)
        self.vehicle_catalog.setAccessibleName("车型资料")
        self.vehicle_catalog.setToolTip("车型资料")
        self.vehicle_catalog.setText("")
        self.vehicle_catalog.setProperty("nav", True)
        self.rail_buttons.append(self.vehicle_catalog)
        nav.addWidget(self.vehicle_catalog, 1)
        self.guide = QWidget()
        guide = QHBoxLayout(self.guide)
        guide.setContentsMargins(0, 0, 0, 0)
        self.guide_title = QPushButton("使用帮助   /   核对证据", objectName="GuideTitle")
        self.guide_title.clicked.connect(self.help)
        guide.addWidget(self.guide_title)
        guide.addStretch()
        close = QPushButton(objectName="GuideClose", accessibleName="收起帮助标题")
        close.setIcon(symbol(0xE711, "#ffffff", "stop"))
        close.setToolTip("收起帮助标题，保留运行状态")
        close.clicked.connect(self.guide.hide)
        guide.addWidget(close)
        self.footer.layout().insertWidget(0, self.guide)
        self.footer.layout().setSpacing(4)
        self.sync_navigation(self.tabs.currentIndex())
        self.scale_chrome()

    @staticmethod
    def divider():
        bar = QFrame(objectName="Divider")
        bar.setFixedSize(1, 25)
        return bar

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "rail_buttons"):
            self.scale_chrome()

    def scale_chrome(self):
        small = self.width() < 1090
        wide = self.width() >= 1360
        rail = 60 if small else (84 if wide else 70)
        self.rail.setFixedWidth(rail)
        mark = int(rail*.67)
        self.brand_icon.setPixmap(self.windowIcon().pixmap(QSize(mark, mark), self.devicePixelRatioF()))
        size = 23 if small else (29 if wide else 26)
        for btn in self.rail_buttons:
            btn.setMaximumHeight(max(34, min(73, (self.height()-mark-67)//10)))
            btn.setIconSize(QSize(size, size))
        self.header.setFixedHeight(56 if small else (80 if wide else 66))
        gutter = 13 if small else (27 if wide else 20)
        self.app_bar.setContentsMargins(gutter, 0, gutter, 0)
        self.app_bar.setSpacing(6 if small else (18 if wide else 12))
        self.edition_tag.setVisible(not small)
        if self.header.property("small") != small or self.header.property("wide") != wide:
            self.header.setProperty("wide", wide)
            for btn in (self.lab.pick, self.lab.export, self.help_button, self.theme_button):
                dim = 26 if wide else 21
                btn.setIconSize(QSize(dim, dim))
            self.header.setProperty("small", small)
            for element in self.header.findChildren(QWidget):
                self.repolish(element)

    def sync_navigation(self, index):
        super().sync_navigation(index)
        if not hasattr(self, "guide"):
            return
        current = self.tabs.widget(index)
        key = next(k for k, (_, widget) in self.navigation.items() if widget is current)
        lab = current is self.lab
        previous = getattr(self, "section", None)
        self.section = key
        self.heading.setText(self.navigation[key][0].accessibleName())
        self.import_scroll.setVisible(key in ("overview", "report", "signals", "evidence") or
                                      (key == "frames" and self.frame_workspace.currentIndex() == 0))
        self.lab.pick.setVisible(lab)
        self.lab.export.setVisible(lab)
        self.body.setContentsMargins(*((0, 0, 0, 0) if lab else (13, 12, 13, 12)))
        self.workspace.setProperty("framed", key not in ("clock", "overview"))
        self.work_layout.setContentsMargins(*((0, 0, 0, 0) if key in ("clock", "overview") else (14, 12, 14, 12)))
        self.repolish(self.workspace)
        if key != previous:
            if lab:
                self.lab.panel.addWidget(self.footer)
            else:
                self.stage.addWidget(self.footer)
            self.footer.setProperty("guide", lab)
            self.guide.setVisible(lab)
            self.footer.layout().setContentsMargins(14, 9, 14, 9)
            self.repolish(self.footer)
            self.repolish(self.status)
            self.footer.show()
            if self.worker is None:
                self.status.setText(self.lab.row_hint() if lab else
                                    f"{self.vehicle_choice.currentText()}   ·   {self.heading.text()}")

    def set_theme(self, value):
        super().set_theme(value)
        self.setStyleSheet(sheet(value))
        p = palette(value)
        if not hasattr(self, "guide"):
            return
        self.lab.set_theme(value)
        down = symbol(0xE70D, p["ink"], "download")
        for combo in self.findChildren(QComboBox):
            arrow = combo.findChild(QLabel, "MenuIndicator")
            if arrow is None and combo.layout() is None:
                arrow = QLabel(objectName="MenuIndicator")
                arrow.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                layout = QHBoxLayout(combo)
                layout.setContentsMargins(0, 0, 8, 0)
                layout.addWidget(arrow, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if arrow is not None:
                arrow.setPixmap(down.pixmap(QSize(11, 11), self.devicePixelRatioF()))
        for key, (btn, _) in self.navigation.items():
            btn.setIcon(icon("signals" if key == "clock" else ("demo" if key == "signals" else key),
                             p["railink"], active="#ffffff"))
        self.vehicle_catalog.setIcon(symbol(0xE8A5, p["railink"]))
        self.theme_button.setToolTip(self.theme_button.text())
        self.theme_button.setAccessibleName(self.theme_button.text())
        self.theme_button.setText("")
        self.theme_button.setIcon(icon("sun" if value == "dark" else "moon", p["ink"]))
        self.theme_button.setIconSize(QSize(24, 24))
        self.help_button.setIcon(symbol(0xE897, p["ink"], "evidence"))
        self.guide_title.setIcon(symbol(0xE736, "#ffffff"))
        for btn in (self.lab.frame, self.guide_title):
            btn.setIconSize(QSize(21, 21))

    def refresh_buttons(self):
        super().refresh_buttons()
        if hasattr(self, "lab"):
            self.lab.refresh()
            self.log_path.setEnabled(self.worker is None)
            self.pick_log.setEnabled(self.worker is None)

    def change_vehicle(self):
        previous = self.vehicle
        section = getattr(self, "section", "clock")
        super().change_vehicle()
        if self.vehicle != previous and hasattr(self, "lab"):
            self.lab.reset()
            self.go(section if section in ("capture", "dm1", "frames") else "clock")

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if (self.worker is None and len(urls) == 1 and urls[0].isLocalFile()
                and Path(urls[0].toLocalFile()).suffix.lower() in (".blf", ".asc")):
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if self.worker is None and len(urls) == 1 and urls[0].isLocalFile():
            path = Path(urls[0].toLocalFile())
            if path.suffix.lower() in (".asc", ".blf") and path.is_file():
                event.acceptProposedAction()
                self.lab.analyze(path)

    def help(self):
        dialog = self.help_dialog()
        dialog.exec()
        dialog.deleteLater()

    def help_dialog(self):
        dialog = QDialog(self)
        # Top-level dialogs and the document viewport can retain the OS light
        # background even when the parent stylesheet supplies night text.
        colors = palette(self.theme_name)
        paper = QPalette(self.palette())
        for role, token in (
            (QPalette.Window, "bg"), (QPalette.WindowText, "ink"),
            (QPalette.Base, "panel"), (QPalette.Text, "ink"),
            (QPalette.Highlight, "accent"), (QPalette.Link, "accent_text"),
        ):
            paper.setColor(role, QColor(colors[token]))
        paper.setColor(QPalette.HighlightedText, QColor("#ffffff"))
        dialog.setPalette(paper)
        dialog.setObjectName("ResearchHelp")
        dialog.setStyleSheet("""
            QDialog#ResearchHelp { background-color:%(bg)s; color:%(ink)s; }
            QDialog#ResearchHelp QLabel { color:%(muted)s; }
            QTextBrowser { background-color:%(panel)s; color:%(ink)s;
                border:1px solid %(edge)s; border-radius:7px; font-size:14px;
                selection-background-color:%(accent)s; selection-color:white; }
        """ % colors)
        dialog.setWindowTitle("CraneDiag · 研发版使用帮助")
        dialog.resize(QSize(810, 615).boundedTo(self.screen().availableSize() - QSize(40, 70)))
        container = QVBoxLayout(dialog)
        tabs = QTabWidget(objectName="ServiceResults")
        container.addWidget(tabs)
        for title, page in (("故障诊断与采集", HELP),
                            ("报文证据", "# 核对时间与原始帧\n\n双击故障记录查看原始帧。首次、末次时间表示日志中观察到的报文时间。\n\n请结合源文件、通道和帧号检查。报文缺失或采样稀疏会影响诊断结果。")):
            text = QTextBrowser()
            text.setPalette(paper)
            text.viewport().setPalette(paper)
            text.setOpenLinks(False)
            text.document().setDocumentMargin(16)
            text.setMarkdown(page)
            tabs.addTab(text, title)
        row = QHBoxLayout()
        row.addWidget(QLabel("CraneDiag   ·   公开源码版"), 1)
        done = QPushButton("关闭")
        done.clicked.connect(dialog.accept)
        row.addWidget(done)
        container.addLayout(row)
        return dialog


def launch_research(args=()):
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CraneDiag.Research")
    app = QApplication.instance() or QApplication(sys.argv[:1])
    w = ResearchWindow(QSettings("CraneDiag", "CraneDiag-research-public"))
    app.setWindowIcon(w.windowIcon())
    w.show()
    if len(args) == 1:
        path = Path(args[0])
        if path.is_file() and path.suffix.lower() in (".asc", ".blf"):
            QTimer.singleShot(0, lambda: w.lab.analyze(path))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(launch_research(sys.argv[1:]))
