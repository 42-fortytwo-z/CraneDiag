"""Fault timeline for the engineering edition."""
import json
from tempfile import TemporaryDirectory
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QScrollArea, QSizePolicy, QTableView, QVBoxLayout, QWidget,
)

from . import research, service_faults as evidence
from .desktop import Table
from .rd_style import Crane, FaultRows, colors, symbol
from .storage import atomic_write



def label(name="", *, muted=False):
    value = QLabel(objectName=name, textFormat=Qt.TextFormat.PlainText, wordWrap=True)
    if muted:
        value.setProperty("muted", True)
    value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return value


class FaultLab(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.result = self.path = self.selected = None
        self.events, self.visible = [], []
        self.theme = colors(host.theme_name)
        self.next_icon = symbol(0xE76C, self.theme["ink"], "run")
        self.pick = host.action("打开报文", "folder", self.choose)
        self.pick.setShortcut("Ctrl+O")
        self.pick.setToolTip("打开 ASC 或 BLF 报文  (Ctrl+O)")
        self.export = host.action("导出报告", "report", self.save)
        self.cancel = host.action("取消", "stop", host.cancel)
        self.demo = host.action("试跑故障样例", "demo", self.run_sample)
        self.sample_dir = TemporaryDirectory(prefix="cranediag-demo-")
        self.sample = Path(self.sample_dir.name) / "demo.asc"
        self.demo.setToolTip("查看合成的当前与历史报码")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.left = QFrame(objectName="FaultPanel")
        layout.addWidget(self.left)
        column = QVBoxLayout(self.left)
        column.setContentsMargins(0, 0, 0, 12)
        column.setSpacing(10)
        self.controls = QVBoxLayout()
        self.controls.setSpacing(12)
        column.addLayout(self.controls)
        top = QHBoxLayout()
        self.controls.addLayout(top)
        self.counter = QLabel("故障记录", objectName="Records")
        top.addWidget(self.counter, 1)
        self.kind_filter = QComboBox(accessibleName="结果类型", objectName="Kinds")
        self.kind_filter.addItems(["全部结果", "故障信号", "当前报码", "历史报码", "现象线索"])
        top.addWidget(self.kind_filter)
        self.search = QLineEdit(placeholderText="搜索故障、信号或 CAN ID", accessibleName="筛选故障", objectName="Query")
        self.search.setClearButtonEnabled(True)
        self.magnifier = self.search.addAction(self.next_icon, QLineEdit.ActionPosition.LeadingPosition)
        self.magnifier.triggered.connect(lambda: self.search.setFocus())
        self.controls.addWidget(self.search)
        self.table = QTableView(objectName="EventList", accessibleName="故障记录")
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setShowGrid(False)
        self.table.setMouseTracking(True)
        self.table.setItemDelegate(FaultRows(self))
        self.table.setToolTip("双击记录查看原始帧。")
        self.table.activated.connect(self.open_item)
        column.addWidget(self.table, 1)
        self.empty = label("RdMeta")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(self.empty, 1)
        self.clear_filter = QPushButton("清除筛选")
        self.clear_filter.clicked.connect(self.clear_search)
        column.addWidget(self.clear_filter, alignment=Qt.AlignmentFlag.AlignHCenter)
        column.addWidget(self.demo, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.scroll = QScrollArea(objectName="EvidenceScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.scroll, 1)
        self.card = QFrame(objectName="Evidence")
        self.scroll.setWidget(self.card)
        self.panel = panel = QVBoxLayout(self.card)
        self.head = QHBoxLayout()
        self.mark = QLabel()
        self.title = label("LabTitle")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.head.addWidget(self.mark)
        self.head.addWidget(self.title, 1)
        panel.addLayout(self.head)
        meta = QHBoxLayout()
        self.kind = label("RdMeta")
        self.file = label("RdMeta")
        self.file.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.summary = label("RdMeta")
        for field in (self.kind, self.file, self.summary):
            field.setWordWrap(False)
            meta.addWidget(field, 1 if field is self.file else 0)
        panel.addLayout(meta)
        self.crane = Crane()
        panel.addWidget(self.crane, 1)
        self.welcome = QWidget()
        idle = QVBoxLayout(self.welcome)
        idle.setContentsMargins(0, 4, 0, 10)
        self.prompt = label("Subhead")
        self.prompt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        idle.addWidget(self.prompt)
        self.browse = host.action("打开报文", "folder", self.choose, primary=True)
        idle.addWidget(self.browse, alignment=Qt.AlignmentFlag.AlignHCenter)
        panel.addWidget(self.welcome)
        self.timing = QWidget()
        self.times = times = QGridLayout(self.timing)
        times.setContentsMargins(4, 2, 4, 2)
        times.setVerticalSpacing(4)
        times.setColumnStretch(1, 1)
        self.first_label = label("TimeCaption")
        self.last_label = label("TimeCaption")
        self.clock = label("TimeValue")
        self.match = label("TimeValue")
        self.gap = label("TimeGap")
        self.gap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for col, title, value in ((0, self.first_label, self.clock), (2, self.last_label, self.match)):
            times.addWidget(title, 0, col)
            value.setWordWrap(False)
            value.setAlignment(Qt.AlignmentFlag.AlignCenter)
            times.addWidget(value, 1, col)
        span = QHBoxLayout()
        for i in range(2):
            rule = QFrame(objectName="TimeRule")
            rule.setFixedHeight(1)
            span.addWidget(rule, 1)
            if not i:
                span.addWidget(self.gap)
        times.addLayout(span, 1, 1)
        panel.addWidget(self.timing)
        self.details = QWidget()
        self.facts = facts = QHBoxLayout(self.details)
        facts.setContentsMargins(0, 1, 0, 1)
        facts.setSpacing(18)
        self.fields = []
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setSpacing(0)
        for i, title in enumerate(("CAN ID", "信号", "首帧", "通道")):
            name = label("EvidenceName")
            name.setText(title)
            name.setMinimumWidth(76)
            value = label("EvidenceValue")
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            grid.addWidget(name, i, 0)
            grid.addWidget(value, i, 1)
            self.fields.append((name, value))
        facts.addLayout(grid, 1)
        actions = QVBoxLayout()
        actions.addStretch()
        self.frame = host.action("查看原始帧", "report", self.show_frame, primary=True)
        actions.addWidget(self.frame)
        actions.addStretch()
        facts.addLayout(actions)
        panel.addWidget(self.details)
        self.raw = label("RawFrame")
        panel.addWidget(self.raw)
        self.kind_filter.currentIndexChanged.connect(self.filter)
        self.search.textChanged.connect(self.filter)
        self.reset()

    @staticmethod
    def stamp(event):
        return evidence.local_text(event.first) if event.first else "距首帧 " + event.time_text

    def clear_search(self):
        with QSignalBlocker(self.kind_filter):
            self.kind_filter.setCurrentIndex(0)
        with QSignalBlocker(self.search):
            self.search.clear()
        self.filter()

    def reset(self):
        self.path = self.result = self.selected = None
        self.events = []
        self.clear_search()
        self.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w, h = self.width(), self.height()
        compact = h < 615 or w < 1010
        side = max(255, min(440, round(w*.29)))
        self.left.setFixedWidth(side)
        gutter = min(30, max(14, w//49))
        large = w >= 1300 and h >= 805
        self.controls.setContentsMargins(gutter, gutter+10 if large else gutter, gutter, 16 if large else 5)
        self.facts.setContentsMargins(*((16, 12, 10, 16) if large else (0, 1, 0, 1)))
        self.times.setContentsMargins(*((28, 5, 32, 9) if large else (4, 2, 4, 2)))
        self.table.verticalHeader().setDefaultSectionSize(max(62, min(106, h//9)))
        self.head.setSpacing(gutter//2)
        self.frame.setMinimumWidth(max(128, int(w*.207)))
        self.counter.setStyleSheet(f"font-size:{max(16, min(26, w//54))}px; font-weight:700;")
        self.panel.setContentsMargins(gutter, gutter, gutter, max(10, gutter//2))
        self.panel.setSpacing(6 if compact else max(10, h//52))
        if self.card.property("compact") != compact or self.card.property("large") != large:
            self.card.setProperty("compact", compact)
            self.card.setProperty("large", large)
            self.left.setProperty("large", large)
            self.controls.setSpacing(18 if large else 12)
            for name, _ in self.fields:
                name.setMinimumWidth(132 if large else 76)
            for widget in [self.card, self.search, self.kind_filter, *self.card.findChildren(QLabel),
                           *self.card.findChildren(QPushButton)]:
                self.host.repolish(widget)
        self.fit_title()
        self.show_filename()

    def show_filename(self):
        filename = self.path.name if self.path else ""
        if self.path and self.width() > 1160:
            filename = "  |   报文文件   " + filename
        room = self.width() - self.left.width() - self.kind.sizeHint().width() - self.summary.sizeHint().width() - 90
        self.file.setText(self.file.fontMetrics().elidedText(filename, Qt.TextElideMode.ElideMiddle, max(0, room)))
        self.file.setToolTip(str(self.path) if self.path else "")

    def fit_title(self):
        n = len(self.title.text())
        maximum = 56 if self.card.property('large') else min(46, max(27, self.width()//30))
        px = min(maximum, max(18, int((self.width()*.68-100)/max(1, n))))
        self.title.setStyleSheet(f"font-size:{px}px; font-weight:700;")
        if self.selected:
            tone = "warning" if self.selected.kind in ("现象线索", "历史报码") else "alert"
            size = max(px, 30)
            self.mark.setPixmap(symbol(0xE7BA, self.theme[tone], "demo").pixmap(
                QSize(size, size), self.devicePixelRatioF()))

    def set_theme(self, theme):
        self.theme = colors(theme)
        self.crane.dark = theme == "dark"
        self.crane.update()
        self.next_icon = symbol(0xE76C, self.theme["ink"], "run")
        self.magnifier.setIcon(symbol(0xE721, self.theme["muted"], "evidence"))
        self.table.viewport().update()
        self.fit_title()

    def set_content(self, has_event):
        self.welcome.setVisible(not has_event)
        self.mark.setVisible(has_event)
        self.details.setVisible(has_event)
        self.timing.setVisible(has_event)
        self.frame.setVisible(has_event)
        self.raw.hide()
        self.raw.clear()
        self.fit_title()
        self.show_filename()
        self.scroll.verticalScrollBar().setValue(0)

    def idle(self, title, message):
        self.title.setText(title)
        self.title.setToolTip("")
        self.prompt.setText(message)
        self.kind.setText(self.host.vehicle_choice.currentText())
        self.browse.setVisible(not self.events and self.path is None)
        self.set_content(False)

    def active(self):
        return getattr(self.host.worker, "reader", None) in (research.analyze, evidence.find_frame)

    def refresh(self):
        free = self.host.worker is None
        self.pick.setEnabled(free)
        self.browse.setEnabled(free)
        self.demo.setEnabled(free)
        self.export.setEnabled(free and self.result is not None)
        self.cancel.setVisible(self.active())
        self.cancel.setEnabled(not self.host.cancel_pending)
        for item in (self.frame, self.table, self.kind_filter, self.search):
            item.setEnabled(free)

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self.host, "打开 CAN 报文", self.host.log_path.text(),
                                               "CAN 报文 (*.asc *.blf)")
        if path:
            self.analyze(Path(path))

    def run_sample(self):
        if self.host.worker is not None:
            return
        try:
            self.sample.write_text(
                "date Sat Dec 05 04:08:38 PM 2026\nbase hex timestamps absolute\n"
                "0.100000 1 18FECA9Ax Rx d 8 44 FF 45 23 27 04 FF FF\n"
                "0.400000 1 18FECA9Ax Rx d 8 44 FF 45 23 27 04 FF FF\n"
                "1.100000 1 18FECB9Ax Rx d 8 44 FF 45 23 27 04 FF FF\n", encoding="ascii")
        except OSError as error:
            self.host.status.setText(f"无法生成样例 · {error}")
            return
        self.analyze(self.sample)

    def analyze(self, path, *, save_report=False):
        h = self.host
        if h.worker is not None:
            return
        h.go("clock")
        self.reset()
        self.path = Path(path).resolve()
        self.autosave = save_report
        h.log_path.setText(str(self.path))
        self.idle("正在分析报文", "正在核对报码、故障信号和现象线索…")
        self.empty.setText("正在解析…")
        h.status.setText("正在分析 " + h.fontMetrics().elidedText(self.path.name, Qt.TextElideMode.ElideMiddle, 470))
        h.start_inspection(self.path, research.analyze, {"vehicle": h.vehicle, "store": h.vehicle_store},
                           self.ready, self.failure, lambda: self.failure("分析已取消"))

    def failure(self, message):
        self.reset()
        self.idle("未生成本次报告", "请核对报文格式、车型和文件路径后重试。")
        self.host.status.setText(message)

    def ready(self, data):
        if self.host.cancel_pending or self.host.close_pending:
            self.failure("分析已取消")
            return
        self.result, self.events = data
        self.filter()
        notes = self.result["engineering"]["notes"].copy()
        if self.autosave:
            path = self.path.with_name("faults.json")
            try:
                atomic_write(path, json.dumps(self.result, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
                notes.append("报告已保存至采集目录")
            except (ValueError, OSError) as error:
                notes.append(f"报告未保存 · {error}")
        prefix = "合成样例  ·  " if self.path == self.sample.resolve() else ""
        self.host.status.setText(prefix + "  ·  ".join(notes or ["点击“查看原始帧”核对报文，也可以双击记录。"]))

    def save(self):
        self.host.export_inspection(self.result, "选择研发报告输出目录", "faults")

    def filter(self, *_):
        mode, text = self.kind_filter.currentText(), self.search.text().strip().casefold()
        previous = self.selected
        self.visible = [e for e in self.events if mode in ("全部结果", e.kind, e.result) and
                        text in " ".join((e.name, e.signal, e.source, str(e.frame))).casefold()]
        rows = [(f"{e.name}   {self.stamp(e)}   {e.result}   {e.source}",) for e in self.visible]
        prev, selection = self.table.model(), self.table.selectionModel()
        self.table.setModel(Table(("故障记录",), rows, self.table))
        if selection is not None:
            selection.deleteLater()
        if prev is not None:
            prev.deleteLater()
        self.table.selectionModel().currentRowChanged.connect(self.show_row)
        self.table.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.clear_filter.setVisible(not rows and bool(self.events))
        self.counter.setText(f"故障记录  {len(rows)}")
        self.kind_filter.setVisible(bool(self.events))
        self.search.setVisible(bool(self.events))
        if self.result is not None:
            stats = self.result["stats"]
            self.summary.setText(f'{stats["scanned_frames"]:,} 帧   ·   {len(self.events)} 组')
        else:
            self.summary.setText("支持 ASC / BLF   ·   单文件最大 512 MiB")
        if rows:
            self.table.selectRow(self.visible.index(previous) if previous in self.visible else 0)
            return
        self.selected = None
        if self.result is None:
            self.empty.setText("等待导入报文")
            self.idle("打开报文，开始诊断", "确认车型后，将一份 ASC 或 BLF 报文拖入窗口。")
        elif self.events:
            self.empty.setText("没有符合条件的记录")
            self.idle("未找到匹配记录", "清除筛选或更换搜索关键词。")
            self.host.status.setText("当前筛选无结果，导出报告仍包含全部记录。")
        else:
            self.empty.setText("没有故障记录")
            self.idle("本段未识别到明确故障", "请核对日志覆盖范围、车型和信号定义。")

    def show_row(self, index, *_):
        if not index.isValid() or index.row() >= len(self.visible):
            return
        e = self.selected = self.visible[index.row()]
        self.title.setText(e.name.replace("BMS · ", "BMS "))
        self.kind.setText(e.kind)
        historical = e.kind == "历史报码"
        self.first_label.setText("首次收到历史报码" if historical else ("首次记录" if e.first else "距首帧"))
        self.last_label.setText("末次接收" if historical else "末次记录")
        self.clock.setText(e.time_text)
        last = evidence.local_text(e.last)[11:] if e.last else f"{e.end_ns/1e9:.3f} s"
        self.match.setText(last)
        self.gap.setText(e.result)
        when = evidence.fault_clock(e.first, e.last, historical) if e.first else "缺少绝对时间基准，按距首帧的秒数显示。"
        self.clock.setToolTip(when)
        self.title.setToolTip(e.name + "\n" + when)
        self.match.setToolTip(when)
        self.gap.setToolTip(e.kind)
        self.fields[0][0].setText("CAN ID" if e.source.startswith("0x") else "来源")
        for (_, value), data in zip(self.fields, (e.source, e.signal, str(e.frame), str(e.channel))):
            value.setText(data)
            value.setToolTip(data)
        self.frame.setText("查看原始帧")
        self.set_content(True)
        self.host.status.setText(self.row_hint())

    def row_hint(self):
        e = self.selected
        if not e:
            return "打开报文或试跑合成样例，查看首次和末次记录时间。"
        prefix = "合成样例   ·   " if self.path == self.sample.resolve() else ""
        when = evidence.fault_clock(e.first, e.last, e.kind == "历史报码") if e.first else "相对时间，缺少日期基准"
        return f"{prefix}{when}   ·   {e.count:,} 条记录"

    def open_item(self, index):
        if index.isValid() and not self.host.worker:
            self.table.selectRow(index.row())
            self.show_frame()

    def show_frame(self):
        if self.host.worker or not self.selected:
            return
        if self.raw.isVisible():
            self.raw.hide()
            self.frame.setText("查看原始帧")
            return
        self.host.start_inspection(self.path, evidence.find_frame,
                                   {"digest": self.result["source_sha256"], "sequence": self.selected.frame},
                                   self.show_raw, self.host.status.setText, lambda: self.host.status.setText("已取消读取"))

    def show_raw(self, row):
        self.raw.setText(f"第 {row[0]} 帧   ·   {row[6] or row[1] + ' s'}   ·   {row[3]}   {row[4]}   {row[5]}")
        self.raw.show()
        self.frame.setText("收起原始帧")
        self.scroll.ensureWidgetVisible(self.raw)
