"""PySide desktop for the local-only replay engine."""
import json
import re
import sys
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import (
    QAbstractTableModel, QModelIndex, QSettings, QSignalBlocker, QSize, Qt, QThread, QTimer, QUrl,
    Signal, Slot,
)
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMainWindow, QProgressBar, QPushButton, QScrollArea, QTabWidget,
    QTableView, QVBoxLayout, QWidget,
)

from . import __version__, capture, dm1, pcan_capture, profile, timing, traffic, uds
from .desktop_style import APP_ICON, icon, palette, stylesheet
from .editions import ENGINEERING, resource_root
from .reporting import export
from .replay import ReplayCancelled, replay
from .storage import atomic_write
from .vehicle_dialog import VehicleDialog
from .vehicles import VEHICLE_LABELS, VehicleStore

DISPLAY = {
    "TRIGGERED": "现象成立", "NOT_TRIGGERED": "本段未触发", "UNKNOWN": "无法判定",
    "SUPPORTED": "候选原因有样例证据支持", "INSUFFICIENT": "证据不足，无法归因",
    "REFUTED": "样例不支持该候选原因", "NOT_EVALUATED": "未评估原因",
}
RESULT_TONE = {"TRIGGERED": "triggered", "NOT_TRIGGERED": "clear", "UNKNOWN": "unknown"}
FRAME_COLS = ("帧号", "相对时间 (s)", "总线", "CAN ID", "类型", "数据 (HEX)")
TRAFFIC_COLS = ("通道", "CAN ID", "帧格式", "方向", "帧数", "最短 (ms)", "平均 (ms)", "最长 (ms)", "最长间隔帧号")
TIMING_COLS = ("核验项", "通道", "CAN ID", "结果", "最长 / 上限 (ms)", "超限间隔", "证据帧号", "说明")
EVID_COLS = ("帧号", "相对时间 (s)", "总线", "信号", "物理值", "单位")
DM1_COLS = ("SPN", "FMI", "车型资料", "相对时间 (s)", "通道", "源地址", "传输", "次数", "原始帧号")
DM1_SUMMARY_COLS = ("SPN", "FMI", "车型资料", "报码条数", "通道", "源地址",
                    "首次 (s)", "末次 (s)", "首次证据帧", "末次证据帧")
FAULT_COLS = ("故障描述", "报码类型", "报码条数", "SPN", "FMI", "通道", "CAN ID / 源地址",
              "首次 (s)", "末次 (s)", "首次证据帧", "末次证据帧")
DM1_ROW_LIMIT = 2000
UDS_COLS = ("相对时间 (s)", "通道", "CAN ID", "服务", "状态", "详情", "原始帧号")
TABLE_WIDTHS = {
    FRAME_COLS: (64, 110, 76, 105, 108, 210),
    TRAFFIC_COLS: (58, 98, 92, 52, 65, 82, 82, 82, 138),
    TIMING_COLS: (146, 54, 98, 96, 137, 80, 90, 152),
    EVID_COLS: (64, 110, 76, 145, 98, 78),
    DM1_COLS: (78, 54, 205, 110, 58, 68, 72, 54, 136),
    DM1_SUMMARY_COLS: (76, 51, 154, 76, 58, 70, 102, 102, 136, 136),
    FAULT_COLS: (212, 90, 76, 76, 51, 58, 104, 102, 102, 136, 136),
    UDS_COLS: (110, 58, 105, 60, 125, 190, 125),
}
PROTOCOL_READERS = {"DM1": dm1.inspect_dm1, "DM2": dm1.inspect_dm2,
                    "AUTO": dm1.inspect_faults, "UDS": uds.inspect_uds}
UDS_STATES = {
    "REQUEST": "请求", "POSITIVE_RESPONSE": "正常响应", "NEGATIVE_RESPONSE": "负响应",
    "RESPONSE_PENDING": "等待响应", "UNMATCHED_RESPONSE": "未配对响应", "REQUEST_TIMEOUT": "请求超时",
    "REQUEST_EOF": "日志结束时未见响应", "ISOTP_TIMEOUT": "多包超时", "ISOTP_EOF": "多包未收全",
    "ISOTP_SEQUENCE": "包序错误", "UNSUPPORTED_REQUEST": "未支持的请求",
}
TIMING_DISPLAY = {"WITHIN_LIMIT": "在上限内", "GAP_EXCEEDED": "间隔超限", "UNKNOWN": "无法核验"}
TIMING_REASONS = {
    "WITHIN_LIMIT": "窗内已观测间隔均在上限内",
    "INTERVAL_OVER_LIMIT": "窗内相邻帧的间隔超过上限",
    "CHANNEL_NOT_OBSERVED": "窗内未观测到该通道数据帧",
    "MESSAGE_NOT_OBSERVED": "窗内未观测到指定报文",
    "ONLY_ONE_FRAME": "窗内仅一帧，无法计算间隔",
    "NO_DISTINCT_TIMESTAMPS": "窗内报文的时间戳均相同",
    "WINDOW_EDGES_UNVERIFIED": "窗边缺少足够的报文观测",
    "INVALID_TIMEBASE": "日志有时间戳异常",
    "CAPTURE_INCOMPLETE": "录制元数据标记为不完整",
    "WINDOW_NOT_COVERED": "日志提前结束或没有有效时间戳",
}


def fmt_id(value, extended):
    return f"0x{value:08X}" if extended else f"0x{value:03X}"


def j1939_preview(report):
    return islice(((message, code) for message in report["messages"] for code in message["dtcs"]), DM1_ROW_LIMIT)


def filter_can_id(text):
    value = text.strip().lower()
    if not value:
        return None
    if re.fullmatch(r"(?:0x)?[0-9a-f]{1,8}", value) and int(value, 16) <= 0x1FFFFFFF:
        return int(value, 16)
    raise ValueError("请输入有效的十六进制 CAN ID。")


def chart_series(points, max_gap, *, hold=False):
    x, y = [], []
    previous = previous_value = None
    for t, v in points:
        if previous is not None and t - previous > max_gap:
            x.append(t)
            y.append(float("nan"))
        elif hold and previous is not None and v != previous_value:
            x.append(t)
            y.append(previous_value)
        x.append(t)
        y.append(v)
        previous, previous_value = t, v
    return x, y


@dataclass
class DesktopResult:
    report: dict
    frames: list
    evidence_frames: dict
    samples: dict
    metadata: dict
    read: int
    sample_limited: bool


class ProfileRun:
    def __init__(self, cap=5000, point_cap=12000):
        self.cap = cap
        self.point_cap = point_cap

    def collect(self, config_path, log, version, cancelled, progress=lambda _: None, *, rule_set=None):
        config = profile.load(config_path, rule_set=rule_set)
        frames, samples = [], defaultdict(list)
        read = 0
        sample_limited = False

        def take_frame(t, seq, frame, bus):
            nonlocal read
            read = seq
            if len(frames) < self.cap:
                kind = ("错误" if frame.is_error_frame else "远程" if frame.is_remote_frame
                        else "扩展" if frame.is_extended_id else "标准")
                if frame.is_fd:
                    kind += " / FD"
                frames.append((seq, f"{t/1e9:.6f}", bus or f"未映射 [{frame.channel}]",
                               fmt_id(frame.arbitration_id, frame.is_extended_id),
                               kind, frame.data.hex(" ").upper()))
            if seq % 2500 == 0:
                progress(seq)

        def take_sample(row):
            nonlocal sample_limited
            points = samples[row["alias"]]
            if len(points) < self.point_cap:
                points.append((row["t_ns"], row["value"]))
            else:
                sample_limited = True

        report = replay(log, config, version, on_frame=take_frame,
                        on_sample=take_sample, cancelled=cancelled)
        evidence = {}
        for finding in report.get("findings", [report["finding"]]):
            for row in finding["evidence"]:
                seq = row["frame_seq"]
                evidence[seq] = (seq, f'{row["t_ns"]/1e9:.6f}', row["bus"],
                                 fmt_id(row["can_id"], row["extended"]),
                                 "扩展" if row["extended"] else "标准",
                                 bytes.fromhex(row["data_hex"]).hex(" ").upper())
        by_name = {(address[0], msg.name): msg for address, msg in config[2].items()}
        metadata = {}
        for alias, spec in config[3].items():
            sig = by_name[(spec["bus"], spec["frame"])].get_signal_by_name(spec["signal"])
            metadata[alias] = {**spec, "binary": sig.length == 1 and sig.scale == 1 and sig.offset == 0}
        return DesktopResult(report, frames, evidence, dict(samples), metadata,
                             max(read, report["stats"].get("read", 0)), sample_limited)


class Table(QAbstractTableModel):
    def __init__(self, headers, rows=(), parent=None):
        super().__init__(parent)
        self.headers = headers
        self.rows = rows

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return str(self.rows[index.row()][index.column()])
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headers[section]
        return super().headerData(section, orientation, role)


class Job(QThread):
    result_ready = Signal(object)
    failed = Signal(str)
    cancelled = Signal()
    progress = Signal(int)

    def __init__(self, cfg, src, version, parent=None, *, rule_set=None):
        super().__init__(parent)
        self.cfg, self.src, self.version = cfg, src, version
        self.rule_set = rule_set

    def run(self):
        try:
            result = ProfileRun().collect(self.cfg, self.src, self.version,
                                          self.isInterruptionRequested, self.progress.emit, rule_set=self.rule_set)
        except ReplayCancelled:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            if self.isInterruptionRequested():
                self.cancelled.emit()
            else:
                self.result_ready.emit(result)


class CaptureJob(QThread):
    progress = Signal(object)
    result_ready = Signal(object)
    failed = Signal(str)

    def __init__(self, folder, parent, *, pcan_config=None):
        super().__init__(parent)
        self.folder = folder
        self.pcan_config = pcan_config

    def run(self):
        try:
            options = {"progress": self.progress.emit, "cancelled": self.isInterruptionRequested}
            if self.pcan_config is None:
                result = capture.record_demo(self.folder, **options)
            else:
                channel, bitrate = self.pcan_config
                result = pcan_capture.record(self.folder, channel, bitrate, duration=None, **options)
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.result_ready.emit(result)


class FileInspectionJob(QThread):
    result_ready = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, log, reader, options, parent):
        super().__init__(parent)
        self.log = log
        self.reader = reader
        self.options = options

    def run(self):
        try:
            result = self.reader(self.log, cancelled=self.isInterruptionRequested, **self.options)
        except ReplayCancelled:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.result_ready.emit(result)


class MainWindow(QMainWindow):
    def __init__(self, config_path, *, edition=ENGINEERING, settings=None, vehicle_store=None):
        super().__init__()
        self.edition, self.settings = edition, settings
        self.default_config = Path(config_path)
        self.vehicle_store = vehicle_store if vehicle_store is not None else VehicleStore()
        vehicle = settings.value("vehicle", "26", type=str) if settings is not None else "26"
        self.vehicle = vehicle if vehicle in VEHICLE_LABELS else "26"
        self.vehicle_configs = {
            vehicle: (
                settings.value(f"vehicles/{vehicle}/profile", str(config_path), type=str),
                settings.value(f"vehicles/{vehicle}/version", "", type=str),
            ) if settings is not None else (str(config_path), "")
            for vehicle in VEHICLE_LABELS
        }
        self.worker = self.result = self.report_path = None
        self.capture_result = None
        self.protocol_report = self.automatic_fault_path = None
        self.protocol_catalog = None
        self.protocol_catalog_index = {}
        self.protocol_catalog_error = ""
        self.traffic_report = None
        self.timing_report = None
        self.frame_rows = []
        self.close_pending = self.cancel_pending = False
        self.navigation = {}
        self.action_icons = {}
        self.setWindowTitle(f"CraneDiag | {edition.title}")
        self.setWindowIcon(QIcon(str(APP_ICON)))
        self.setMinimumWidth(920)
        root = QWidget(objectName="Shell")
        outer = QHBoxLayout(root)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(16)
        self.setCentralWidget(root)

        rail = QFrame(objectName="Nav")
        rail.setFixedWidth(180)
        nav = QVBoxLayout(rail)
        nav.setContentsMargins(12, 18, 12, 15)
        nav.setSpacing(4)
        lockup = QHBoxLayout()
        lockup.setSpacing(8)
        brand = QLabel()
        self.brand_icon = brand
        brand.setPixmap(self.windowIcon().pixmap(QSize(36, 36), self.devicePixelRatioF()))
        lockup.addWidget(brand)
        name = QVBoxLayout()
        name.setSpacing(0)
        name.addWidget(QLabel("CraneDiag", objectName="Brand"))
        intro = QLabel(edition.title, objectName="Edition")
        intro.setProperty("muted", True)
        name.addWidget(intro)
        lockup.addLayout(name, 1)
        nav.addLayout(lockup)
        nav.addSpacing(10 if edition.engineering else 20)
        self.nav_layout = nav
        outer.addWidget(rail)

        page = QWidget()
        stage = QVBoxLayout(page)
        stage.setContentsMargins(0, 0, 0, 0)
        stage.setSpacing(12)
        outer.addWidget(page, 1)
        head = QHBoxLayout()
        self.app_bar = head
        head.setSpacing(8)
        hlabels = QVBoxLayout()
        hlabels.setSpacing(2)
        models = QHBoxLayout()
        models.setSpacing(7)
        self.vehicle_choice = QComboBox(accessibleName="车型")
        for key, label in VEHICLE_LABELS.items():
            self.vehicle_choice.addItem(label, key)
        self.vehicle_choice.setCurrentIndex(self.vehicle_choice.findData(self.vehicle))
        models.addWidget(self.vehicle_choice)
        self.vehicle_catalog = self.action("车型资料", "report", self.open_vehicle_catalog)
        models.addWidget(self.vehicle_catalog)
        models.addStretch()
        hlabels.addLayout(models)
        self.heading = QLabel("诊断概览", objectName="Title")
        hlabels.addWidget(self.heading)
        head.addLayout(hlabels, 1)
        badge = QFrame(objectName="ModeBadge")
        mode = QHBoxLayout(badge)
        mode.setContentsMargins(9, 6, 10, 6)
        mode.setSpacing(4)
        self.mode_dot = QLabel()
        mode.addWidget(self.mode_dot)
        mode.addWidget(QLabel("本地诊断"))
        head.addWidget(badge, alignment=Qt.AlignmentFlag.AlignVCenter)
        self.theme_button = QPushButton()
        self.theme_button.setIconSize(QSize(17, 17))
        self.theme_button.clicked.connect(self.toggle_theme)
        head.addWidget(self.theme_button)
        stage.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(12)
        stage.addLayout(body, 1)
        self.workspace, self.work_layout = self.card("Workspace")
        body.addWidget(self.workspace, 1)

        self.finding_bar = QWidget()
        selection = QHBoxLayout(self.finding_bar)
        selection.setContentsMargins(0, 0, 0, 0)
        self.finding_choice = QComboBox()
        self.finding_choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.finding_choice.setMinimumContentsLength(14)
        caption = QLabel("当前规则")
        caption.setBuddy(self.finding_choice)
        selection.addWidget(caption)
        selection.addWidget(self.finding_choice, 1)
        self.finding_bar.hide()
        self.finding_choice.currentIndexChanged.connect(self.render_finding)
        self.work_layout.addWidget(self.finding_bar)
        self.tabs = QTabWidget()
        self.tabs.tabBar().hide()
        self.work_layout.addWidget(self.tabs, 1)

        self.overview = QWidget()
        ov = QVBoxLayout(self.overview)
        ov.setContentsMargins(0, 0, 0, 0)
        ov.setSpacing(12)
        result_hero, hero = self.card("ResultHero", (18, 15, 18, 16))
        self.state_label = QLabel(objectName="ResultState")
        self.set_result_state("等待导入")
        hero.addWidget(self.state_label, alignment=Qt.AlignmentFlag.AlignLeft)
        self.summary = QLabel("导入一份日志，开始离线诊断。", objectName="Headline")
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        hero.addWidget(self.summary)
        self.cause = QLabel("当前仅支持已验证的 DEMO 合成配置。")
        self.cause.setTextFormat(Qt.TextFormat.PlainText)
        self.cause.setWordWrap(True)
        self.cause.setProperty("muted", True)
        hero.addWidget(self.cause)
        ov.addWidget(result_hero)
        metrics = QHBoxLayout()
        metrics.setSpacing(10)
        self.metrics = []
        self.metric_icons = {}
        for label, symbol in (("已读取帧", "frames"), ("证据帧", "evidence"), ("会话时长", "clock")):
            frame, inner = self.card("Metric", (12, 9, 12, 9))
            field = QHBoxLayout()
            field.setSpacing(5)
            mark = QLabel()
            self.metric_icons[symbol] = mark
            field.addWidget(mark)
            d = QLabel(label)
            d.setProperty("muted", True)
            field.addWidget(d, 1)
            inner.addLayout(field)
            value = QLabel("—", objectName="MetricValue")
            inner.addWidget(value)
            self.metrics.append(value)
            metrics.addWidget(frame, 1)
        ov.addLayout(metrics)
        hint, hl = self.card()
        hl.addWidget(QLabel("下一步", objectName="Subhead"))
        self.next_step = QLabel("可试跑合成样例，查看诊断结论与证据。")
        self.next_step.setWordWrap(True)
        self.next_step.setProperty("muted", True)
        hl.addWidget(self.next_step)
        self.evidence_button = self.action("查看诊断证据", "evidence", lambda: self.go("evidence"))
        hl.addWidget(self.evidence_button, alignment=Qt.AlignmentFlag.AlignLeft)
        ov.addWidget(hint)
        ov.addStretch()

        self.frames = self.table(FRAME_COLS)
        self.evidence = self.table(EVID_COLS)
        if edition.engineering:
            self.evidence.doubleClicked.connect(lambda _: self.locate_evidence())
            self.evidence.setToolTip("双击证据可跳转到对应原始帧")
        self.graph_tab = QWidget()
        gl = QVBoxLayout(self.graph_tab)
        gl.setContentsMargins(4, 4, 4, 4)
        selector = QHBoxLayout()
        self.signal_choice = QComboBox()
        selector.addWidget(QLabel("信号选择"))
        selector.addWidget(self.signal_choice, 1)
        gl.addLayout(selector)
        self.graph = pg.PlotWidget()
        self.graph.showGrid(x=True, y=True, alpha=0.25)
        self.graph.setLabel("bottom", "相对时间", units="s")
        gl.addWidget(self.graph)
        self.graph_note = QLabel("仅显示已解码样点；超过信号有效期的区间断线。")
        self.graph_note.setWordWrap(True)
        self.graph_note.setProperty("muted", True)
        gl.addWidget(self.graph_note)
        self.signal_choice.currentIndexChanged.connect(self.plot_signal)

        report = QWidget()
        rl = QVBoxLayout(report)
        rl.setContentsMargins(4, 4, 4, 4)
        rl.setSpacing(12)
        rl.addWidget(QLabel("导出离线诊断报告", objectName="Subhead"))
        self.report_info = QLabel("诊断结束后，可把报告导出到本地。")
        self.report_info.setWordWrap(True)
        self.report_info.setTextFormat(Qt.TextFormat.PlainText)
        rl.addWidget(self.report_info)
        self.save_button = self.action("导出 HTML / JSON", "download", self.choose_export, primary=True)
        self.open_button = self.action("打开 HTML 报告", "open", self.open_report)
        rr = QHBoxLayout()
        rr.addWidget(self.save_button)
        rr.addWidget(self.open_button)
        rr.addStretch()
        rl.addLayout(rr)
        rl.addStretch()

        self.nav_section("离线诊断")
        self.add_page("overview", "诊断概览", self.overview)
        self.add_page("evidence", "诊断证据", self.evidence)
        self.add_page("report", "报告导出", report)
        if edition.engineering:
            nav.addSpacing(13)
            self.nav_section("研发工具")
            self.add_page("frames", "报文工作台", self.build_frame_workspace())
            self.add_page("signals", "信号曲线", self.graph_tab)
            self.add_page("dm1", "离线协议", self.protocol_page())
            self.add_page("capture", "报文采集", self.capture_page())
        else:
            self.graph_tab.hide()
            self.frames.hide()
        self.tabs.currentChanged.connect(self.sync_navigation)
        self.go("overview")
        nav.addStretch()
        foot = QLabel(f"v{__version__}", objectName="Build")
        foot.setProperty("muted", True)
        nav.addWidget(foot)

        sidebar = QWidget()
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(12)
        importer, imp = self.card()
        imp.addWidget(QLabel("日志导入", objectName="Subhead"))
        guide = QLabel("BLF / ASC · 只读")
        guide.setProperty("muted", True)
        imp.addWidget(guide)
        self.log_path = QLineEdit()
        self.log_path.setPlaceholderText("选择 CAN 日志")
        self.log_path.setAccessibleName("CAN 日志路径")
        self.log_path.textChanged.connect(self.log_path.setToolTip)
        imp.addWidget(self.log_path)
        self.pick_log = self.action("选择日志文件", "folder", self.choose_log)
        imp.addWidget(self.pick_log)
        config, version = self.vehicle_configs[self.vehicle]
        self.cfg_path = QLineEdit(config)
        self.cfg_path.setToolTip(config)
        self.cfg_path.textChanged.connect(self.cfg_path.setToolTip)
        self.version = QLineEdit(version, placeholderText="留空使用 DEMO")
        self.advanced = QWidget()
        form = QVBoxLayout(self.advanced)
        form.setContentsMargins(0, 2, 0, 2)
        config_label = QLabel("当前车型的规则配置目录")
        config_label.setBuddy(self.cfg_path)
        form.addWidget(config_label)
        form.addWidget(self.path_field(self.cfg_path, self.action("浏览", "folder", self.choose_config)))
        version_label = QLabel("软件版本")
        version_label.setBuddy(self.version)
        form.addWidget(version_label)
        form.addWidget(self.version)
        imp.addWidget(self.advanced)
        if not edition.engineering:
            self.version.hide()
            self.advanced.hide()
        self.run_button = self.action("开始诊断", "run", self.start, primary=True)
        imp.addWidget(self.run_button)
        self.demo_button = self.action("试跑合成样例", "demo", self.open_demo)
        imp.addWidget(self.demo_button)
        if edition.engineering:
            self.multi_demo_button = self.action("试跑多规则样例", "demo", self.open_multi_demo)
            imp.addWidget(self.multi_demo_button)
        self.cancel_button = self.action("取消诊断", "stop", self.cancel)
        imp.addWidget(self.cancel_button)
        side.addWidget(importer)
        side.addStretch()
        import_scroll = QScrollArea()
        import_scroll.setFrameShape(QFrame.Shape.NoFrame)
        import_scroll.setFixedWidth(292)
        import_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        import_scroll.setWidgetResizable(True)
        import_scroll.setWidget(sidebar)
        import_scroll.viewport().setAutoFillBackground(False)
        sidebar.setAutoFillBackground(False)
        body.addWidget(import_scroll)
        self.import_scroll = import_scroll

        footer, fl = self.card("StatusBar", (11, 7, 11, 7))
        self.status = QLabel("就绪 · 选择日志或试跑样例。")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        fl.addWidget(self.status)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setTextVisible(False)
        self.busy.setMaximumHeight(4)
        self.busy.hide()
        fl.addWidget(self.busy)
        stage.addWidget(footer)
        saved = self.settings.value("theme", "light") if self.settings else "light"
        self.set_theme(saved if saved in ("light", "dark") else "light")
        self.vehicle_choice.currentIndexChanged.connect(self.change_vehicle)
        self.cfg_path.textChanged.connect(self.save_vehicle_config)
        self.version.textChanged.connect(self.save_vehicle_config)
        self.refresh_buttons()
        self.pick_log.setFocus()
        # QScreen reports the work area in logical pixels. Leave space for the native frame.
        available = self.screen().availableSize() - QSize(24, 56)
        self.resize(QSize(1600, 900).boundedTo(available))

    @staticmethod
    def card(name="Card", margins=(14, 12, 14, 12)):
        widget = QFrame(objectName=name)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(*margins)
        layout.setSpacing(8)
        return widget, layout

    def action(self, label, symbol, callback, *, primary=False):
        button = QPushButton(label)
        button.setIconSize(QSize(17, 17))
        button.setProperty("primary", primary)
        button.clicked.connect(callback)
        self.action_icons[button] = symbol
        return button

    def nav_section(self, text):
        caption = QLabel(text, objectName="NavSection")
        caption.setProperty("muted", True)
        self.nav_layout.addWidget(caption)

    def add_page(self, key, title, widget):
        self.tabs.addTab(widget, title)
        button = QPushButton(title)
        button.setProperty("nav", True)
        button.setIconSize(QSize(18, 18))
        button.setCheckable(True)
        button.clicked.connect(lambda checked=False, page=key: self.go(page))
        self.navigation[key] = (button, widget)
        self.nav_layout.addWidget(button)

    def go(self, key):
        _, widget = self.navigation[key]
        self.tabs.setCurrentWidget(widget)
        self.sync_navigation(self.tabs.currentIndex())

    @Slot(int)
    def sync_navigation(self, index):
        page = self.tabs.widget(index)
        self.finding_bar.setVisible(
            self.finding_choice.count() > 1 and page in (self.overview, self.evidence, self.graph_tab)
        )
        for button, widget in self.navigation.values():
            active = page is widget
            button.setChecked(active)
            if active:
                self.heading.setText(button.text())
        framed = page is not self.overview
        if self.workspace.property("framed") != framed:
            self.workspace.setProperty("framed", framed)
            self.work_layout.setContentsMargins(*((14, 12, 14, 12) if framed else (0, 0, 0, 0)))
            self.repolish(self.workspace)

    def set_theme(self, value):
        self.theme_name = value
        p = palette(value)
        self.setStyleSheet(stylesheet(value))
        self.theme_button.setText("切换日间" if value == "dark" else "切换夜间")
        self.theme_button.setIcon(icon("sun" if value == "dark" else "moon", p["ink"]))
        self.mode_dot.setPixmap(icon("offline", p["accent_text"]).pixmap(QSize(12, 12), self.devicePixelRatioF()))
        for key, (button, _) in self.navigation.items():
            button.setIcon(icon(key, p["railink"], active=p["railaccent"]))
        for button, symbol in self.action_icons.items():
            foreground = "#ffffff" if button.property("primary") else p["ink"]
            button.setIcon(icon(symbol, foreground, disabled=p["muted"]))
        for symbol, mark in self.metric_icons.items():
            mark.setPixmap(icon(symbol, p["accent_text"]).pixmap(QSize(17, 17), self.devicePixelRatioF()))
        self.graph.setBackground(p["graph"])
        for name in ("left", "bottom"):
            axis = self.graph.getAxis(name)
            axis.setPen(pg.mkPen(p["edge"]))
            axis.setTextPen(pg.mkPen(p["muted"]))
        self.plot_signal(self.signal_choice.currentIndex())

    def toggle_theme(self):
        self.set_theme("light" if self.theme_name == "dark" else "dark")
        if self.settings is not None:
            self.settings.setValue("theme", self.theme_name)
            self.settings.sync()

    def table(self, headers):
        t = QTableView()
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setAlternatingRowColors(True)
        t.setShowGrid(False)
        t.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        t.verticalHeader().hide()
        t.verticalHeader().setDefaultSectionSize(29)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        t.horizontalHeader().setMinimumSectionSize(48)
        t.horizontalHeader().setStretchLastSection(True)
        self.set_rows(t, headers, [])
        return t

    def set_rows(self, table, headers, rows):
        previous = table.model()
        table.setModel(Table(headers, rows, table))
        if previous is None or previous.headers != headers:
            for column, width in enumerate(TABLE_WIDTHS[headers]):
                table.setColumnWidth(column, width)
        if previous is not None:
            previous.deleteLater()

    @staticmethod
    def path_field(edit, button):
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(edit, 1)
        row.addWidget(button)
        return container

    def choose_config(self):
        value = QFileDialog.getExistingDirectory(self, "选择 DEMO 配置目录", self.cfg_path.text())
        if value:
            self.cfg_path.setText(value)

    def save_vehicle_config(self):
        config, version = self.cfg_path.text(), self.version.text()
        self.vehicle_configs[self.vehicle] = config, version
        if self.settings is not None:
            self.settings.setValue(f"vehicles/{self.vehicle}/profile", config)
            self.settings.setValue(f"vehicles/{self.vehicle}/version", version)

    def open_vehicle_catalog(self, *, snapshot=None):
        dialog = VehicleDialog(self.vehicle, self.vehicle_store, self, snapshot=snapshot)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def change_vehicle(self):
        key = self.vehicle_choice.currentData()
        if key not in VEHICLE_LABELS or self.worker is not None:
            with QSignalBlocker(self.vehicle_choice):
                self.vehicle_choice.setCurrentIndex(self.vehicle_choice.findData(self.vehicle))
            return
        if key == self.vehicle:
            return
        self.vehicle = key
        if self.settings is not None:
            self.settings.setValue("vehicle", key)
        with QSignalBlocker(self.cfg_path), QSignalBlocker(self.version):
            config, version = self.vehicle_configs[key]
            self.cfg_path.setText(config)
            self.cfg_path.setToolTip(config)
            self.version.setText(version)
        self.log_path.clear()
        self.clear_diagnosis()
        self.set_result_state("等待导入")
        self.summary.setText("导入一份日志，开始离线诊断。")
        self.cause.setText("当前仅支持已验证的 DEMO 合成配置。")
        self.report_info.setText("诊断结束后，可把报告导出到本地。")
        self.next_step.setText("选择车型资料可查看该车型的故障码和规则依据。")
        if self.edition.engineering:
            self.clear_vehicle_tools()
        self.go("overview")
        self.status.setText(f"已切换至 {VEHICLE_LABELS[key]} · 请选择对应日志。")
        self.refresh_buttons()

    def clear_vehicle_tools(self):
        self.traffic_report = self.timing_report = self.capture_result = None
        self.populate_channels(self.traffic_channel, "通道", ())
        self.traffic_id.clear()
        self.set_rows(self.traffic_table, TRAFFIC_COLS, [])
        self.traffic_summary.setText("选择 BLF 或 ASC。全段统计不需要 DBC。")
        self.timing_log.clear()
        self.timing_policy.clear()
        self.set_rows(self.timing_table, TIMING_COLS, [])
        self.timing_summary.setText("按配置中的应发送时间窗核验报文间隔。")
        self.capture_state.setText("就绪 · 选择目录并录制合成样例。")
        self.capture_counts.setText("总计 0 帧 · Drive 0 · Range 0")
        self.uds_request_id.clear()
        self.uds_response_id.clear()
        self.uds_extended.setChecked(False)
        self.protocol_changed(self.protocol_mode.currentIndex())

    def choose_log(self):
        value, _ = QFileDialog.getOpenFileName(self, "选择离线日志", "", "CAN logs (*.blf *.asc)")
        if value:
            self.log_path.setText(value)

    def open_demo(self, *, rule_set=None):
        example = resource_root() / "examples/traces/abnormal.blf"
        if not example.is_file():
            self.status.setText("未找到样例，请从项目根目录启动或手动选择日志。")
            return
        self.start(rule_set=rule_set, demo_log=example)

    def open_multi_demo(self):
        self.open_demo(rule_set="demo-suite.yaml")

    def make_channel_filter(self, kind, changed):
        channel = QComboBox()
        channel.setAccessibleName(kind)
        channel.setMaximumWidth(170)
        channel.addItem(f"全部{kind}")
        channel.currentIndexChanged.connect(changed)
        identifier = QLineEdit(placeholderText="CAN ID（十六进制）")
        identifier.setAccessibleName("按十六进制 CAN ID 筛选")
        identifier.setMaximumWidth(190)
        identifier.textChanged.connect(changed)
        controls = QHBoxLayout()
        controls.addWidget(channel)
        controls.addWidget(identifier, 1)
        return channel, identifier, controls

    @staticmethod
    def populate_channels(combo, kind, values):
        with QSignalBlocker(combo):
            combo.clear()
            combo.addItem(f"全部{kind}")
            for value in dict.fromkeys(values):
                combo.addItem(str(value) if value is not None else "未知", value)

    def build_frame_workspace(self):
        self.frame_workspace = QTabWidget(objectName="FrameWorkspace")
        self.frame_preview = QWidget()
        view = QVBoxLayout(self.frame_preview)
        view.setContentsMargins(0, 9, 0, 0)
        view.setSpacing(8)
        self.frame_bus, self.frame_id, filters = self.make_channel_filter("总线", self.render_frame_preview)
        clear = QPushButton("清除筛选")
        clear.clicked.connect(self.clear_frame_filters)
        filters.addWidget(clear)
        filters.addStretch()
        view.addLayout(filters)
        self.frame_summary = QLabel("导入日志并诊断后，可查看报文预览。")
        self.frame_summary.setProperty("muted", True)
        self.frame_summary.setWordWrap(True)
        view.addWidget(self.frame_summary)
        view.addWidget(self.frames, 1)
        self.frame_workspace.addTab(self.frame_preview, "报文预览")

        self.traffic_page = QWidget()
        stats = QVBoxLayout(self.traffic_page)
        stats.setContentsMargins(0, 9, 0, 0)
        stats.setSpacing(8)
        actions = QHBoxLayout()
        self.traffic_pick = self.action("选择并统计", "folder", self.start_traffic, primary=True)
        self.traffic_stop = self.action("停止统计", "stop", self.cancel)
        self.traffic_save = self.action("导出 JSON", "download", self.export_traffic)
        for button in (self.traffic_pick, self.traffic_stop, self.traffic_save):
            actions.addWidget(button)
        actions.addStretch()
        stats.addLayout(actions)
        self.traffic_summary = QLabel("选择 BLF 或 ASC。全段统计不需要 DBC。")
        self.traffic_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.traffic_summary.setWordWrap(True)
        stats.addWidget(self.traffic_summary)
        self.traffic_channel, self.traffic_id, filters = self.make_channel_filter("通道", self.render_traffic)
        filters.addStretch()
        stats.addLayout(filters)
        self.traffic_table = self.table(TRAFFIC_COLS)
        stats.addWidget(self.traffic_table, 1)
        self.frame_workspace.addTab(self.traffic_page, "全段统计")
        self.frame_workspace.addTab(self.build_timing_page(), "周期核验")
        return self.frame_workspace

    def build_timing_page(self):
        self.timing_page = QWidget()
        layout = QVBoxLayout(self.timing_page)
        layout.setContentsMargins(0, 9, 0, 0)
        layout.setSpacing(8)
        self.timing_inputs = QWidget()
        form = QFormLayout(self.timing_inputs)
        form.setContentsMargins(0, 0, 0, 0)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.timing_policy = QLineEdit(placeholderText="JSON 核验配置")
        self.timing_log = QLineEdit(placeholderText="BLF 或 ASC 日志")
        for label, edit, file_filter in (
            ("核验配置", self.timing_policy, "JSON (*.json)"),
            ("CAN 日志", self.timing_log, "CAN logs (*.blf *.asc)"),
        ):
            edit.textChanged.connect(edit.setToolTip)
            caption = QLabel(label)
            caption.setBuddy(edit)
            browse = self.action("浏览", "folder",
                                 lambda _checked=False, e=edit, f=file_filter, t=label: self.pick_timing_file(e, f, t))
            browse.setAccessibleName(f"选择{label}")
            form.addRow(caption, self.path_field(edit, browse))
        layout.addWidget(self.timing_inputs)

        actions = QHBoxLayout()
        self.timing_run = self.action("开始核验", "run", self.start_timing, primary=True)
        self.timing_stop = self.action("停止核验", "stop", self.cancel)
        self.timing_save = self.action("导出 JSON", "download", self.export_timing)
        for button in (self.timing_run, self.timing_stop, self.timing_save):
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)

        info = QHBoxLayout()
        self.timing_summary = QLabel("按配置中的应发送时间窗核验报文间隔。")
        self.timing_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.timing_summary.setWordWrap(True)
        info.addWidget(self.timing_summary, 1)
        self.timing_demo = self.action("试跑合成样例", "demo", self.start_timing_demo)
        info.addWidget(self.timing_demo)
        layout.addLayout(info)
        self.timing_table = self.table(TIMING_COLS)
        layout.addWidget(self.timing_table, 1)
        return self.timing_page

    def pick_timing_file(self, field, file_filter, title):
        path, _ = QFileDialog.getOpenFileName(self, f"选择{title}", field.text(), file_filter)
        if path:
            field.setText(path)

    def start_timing_demo(self):
        root = resource_root()
        self.timing_policy.setText(str(root / "profiles/demo/timing.json"))
        self.timing_log.setText(str(root / "examples/traces/abnormal.blf"))
        self.start_timing()

    def start_timing(self):
        if self.worker is not None:
            return
        policy = self.timing_policy.text().strip()
        log = self.timing_log.text().strip()
        if not policy or not log:
            self.timing_summary.setText("请选择核验配置和 CAN 日志。")
            return
        self.timing_report = None
        self.set_rows(self.timing_table, TIMING_COLS, [])
        self.timing_summary.setText("正在读取日志并核验周期…")
        self.status.setText("正在核验报文间隔…")
        self.start_inspection(log, timing.inspect_timing, {"policy": Path(policy)}, self.present_timing,
                              self.timing_failed, self.show_timing_cancelled)

    @Slot()
    def show_timing_cancelled(self):
        self.timing_summary.setText("周期核验已停止。")
        self.status.setText("周期核验已停止。")

    @Slot(str)
    def timing_failed(self, message):
        if self.cancel_pending:
            self.show_timing_cancelled()
        else:
            self.timing_summary.setText(f"核验失败 · {message}")
            self.status.setText("周期核验失败。")

    @Slot(object)
    def present_timing(self, data):
        if self.cancel_pending:
            self.show_timing_cancelled()
            return
        self.timing_report = data
        rows = []
        for item in data["results"]:
            maximum = item["max_interval_ns"]
            interval = f"{maximum / 1e6:.3f}" if maximum is not None else "—"
            evidence = " → ".join(map(str, item["max_interval_frames"])) or "—"
            rows.append((item["name"], item["channel"], fmt_id(item["can_id"], item["extended"]),
                         TIMING_DISPLAY[item["state"]], f'{interval} / {item["max_gap_ms"]}',
                         item["over_limit_intervals"], evidence, TIMING_REASONS[item["reason"]]))
        self.set_rows(self.timing_table, TIMING_COLS, rows)
        p = data["policy"]
        scope = "DEMO 合成阈值" if p["demo"] else "按导入配置核验"
        window = p["window_ms"]
        self.timing_summary.setText(
            f'{scope} · {data["source"]} · {len(rows)} 项 · 时间窗 {window["start"]}–{window["end"]} ms'
        )
        self.status.setText(f'周期核验完成 · 扫描 {data["scanned_frames"]:,} 帧')

    def export_timing(self):
        self.export_inspection(self.timing_report, "选择周期核验输出目录", "timing")

    def clear_frame_filters(self):
        with QSignalBlocker(self.frame_bus), QSignalBlocker(self.frame_id):
            self.frame_bus.setCurrentIndex(0)
            self.frame_id.clear()
        self.render_frame_preview()

    def set_frame_preview(self, rows):
        self.frame_rows = list(rows)
        if self.edition.engineering:
            self.populate_channels(self.frame_bus, "总线", (row[2] for row in self.frame_rows))
            self.clear_frame_filters()
        else:
            self.set_rows(self.frames, FRAME_COLS, rows)

    def render_frame_preview(self):
        try:
            identifier = filter_can_id(self.frame_id.text())
        except ValueError as exc:
            self.set_rows(self.frames, FRAME_COLS, [])
            self.frame_summary.setText(str(exc))
            return
        bus = self.frame_bus.currentData()
        rows = [row for row in self.frame_rows
                if (bus is None or bus == row[2]) and (identifier is None or identifier == int(row[3], 16))]
        self.set_rows(self.frames, FRAME_COLS, rows)
        if self.result is None:
            self.frame_summary.setText("导入日志并诊断后，可查看报文预览。")
        else:
            self.frame_summary.setText(
                f"显示 {len(rows):,} / {len(self.frame_rows):,} 条预览 · 源读取 {self.result.read:,} 帧"
            )

    def start_traffic(self):
        if self.worker is not None:
            return
        selected, _ = QFileDialog.getOpenFileName(
            self, "选择报文统计日志", self.log_path.text(), "CAN logs (*.blf *.asc)",
        )
        if not selected:
            return
        self.traffic_report = None
        if not self.timing_log.text():
            self.timing_log.setText(selected)
        self.populate_channels(self.traffic_channel, "通道", ())
        self.traffic_id.clear()
        self.set_rows(self.traffic_table, TRAFFIC_COLS, [])
        self.traffic_summary.setText("正在扫描全段日志…")
        self.status.setText("正在统计日志中的报文间隔…")
        self.start_inspection(selected, traffic.inspect_traffic, {}, self.present_traffic,
                              self.traffic_failed, self.show_traffic_cancelled)

    @Slot()
    def show_traffic_cancelled(self):
        self.traffic_summary.setText("统计已停止。")
        self.status.setText("报文统计已停止。")

    @Slot(str)
    def traffic_failed(self, message):
        if self.cancel_pending:
            self.show_traffic_cancelled()
        else:
            self.traffic_summary.setText(f"统计失败 · {message}")
            self.status.setText("报文统计失败。")

    @Slot(object)
    def present_traffic(self, data):
        if self.cancel_pending:
            self.show_traffic_cancelled()
            return
        self.traffic_report = data
        self.populate_channels(self.traffic_channel, "通道", (row["channel"] for row in data["streams"]))
        self.render_traffic()
        self.status.setText(f'统计完成 · 已扫描 {data["stats"]["scanned_frames"]:,} 帧')

    def render_traffic(self):
        if self.traffic_report is None:
            return
        try:
            identifier = filter_can_id(self.traffic_id.text())
        except ValueError as exc:
            self.set_rows(self.traffic_table, TRAFFIC_COLS, [])
            self.traffic_summary.setText(str(exc))
            return
        data = self.traffic_report
        channel = self.traffic_channel.currentData()
        all_channels = self.traffic_channel.currentIndex() == 0
        rows = []
        streams = sorted(data["streams"], key=lambda row: row["max_interval_ns"] or 0, reverse=True)
        for item in streams:
            if ((not all_channels and channel != item["channel"])
                    or (identifier is not None and identifier != item["can_id"])):
                continue
            kind = "扩展" if item["extended"] else "标准"
            if item["fd"]:
                kind += " / FD"
            values = [f"{item[name] / 1e6:.3f}" if item[name] is not None else "—"
                      for name in ("min_interval_ns", "mean_interval_ns", "max_interval_ns")]
            evidence = " → ".join(map(str, item["max_interval_frames"])) or "—"
            rows.append((item["channel"] if item["channel"] is not None else "未知",
                         fmt_id(item["can_id"], item["extended"]), kind, item["direction"], item["frames"],
                         *values, evidence))
        self.set_rows(self.traffic_table, TRAFFIC_COLS, rows)
        totals = data["stats"]
        summary = (f'{data["source"]} · 数据帧 {totals["data_frames"]:,} · 错误 {totals["error_frames"]:,}'
                   f' · 远程 {totals["remote_frames"]:,} · 显示 {len(rows):,}/{totals["stream_count"]:,} 组')
        skipped = sum(totals["reader_quality"].values())
        if skipped:
            summary += f"\n时间戳异常，跳过 {skipped:,} 帧。"
        if totals["untracked_data_frames"]:
            summary += f'\n分组达到上限，{totals["untracked_data_frames"]:,} 条数据帧未进入周期统计。'
        if totals.get("capture_quality", {}).get("state", "COMPLETE") != "COMPLETE":
            summary += "\n录制未完整。"
        self.traffic_summary.setText(summary)

    def export_traffic(self):
        self.export_inspection(self.traffic_report, "选择报文统计输出目录", "traffic")

    def capture_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("DEMO 虚拟 CAN · 双通道", objectName="Subhead"))
        self.capture_state = QLabel("就绪 · 选择目录并录制合成样例。")
        self.capture_state.setWordWrap(True)
        self.capture_state.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.capture_state)
        self.capture_counts = QLabel("总计 0 帧 · Drive 0 · Range 0")
        layout.addWidget(self.capture_counts)
        actions = QHBoxLayout()
        self.capture_button = self.action("录制虚拟样例", "capture", self.start_capture, primary=True)
        self.capture_stop = self.action("停止录制", "stop", self.cancel)
        self.capture_replay = self.action("回放录制", "run", self.replay_capture)
        for button in (self.capture_button, self.capture_stop, self.capture_replay):
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)

        layout.addWidget(QLabel("PCAN · 经典 CAN 只听采集", objectName="Subhead"))
        self.pcan_status = QLabel("识别适配器后，选择已接线且空闲的通道和波特率。")
        self.pcan_status.setWordWrap(True)
        self.pcan_status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.pcan_status)
        self.pcan_channel = QComboBox(accessibleName="PCAN 通道")
        self.pcan_channel.addItem("等待识别 PCAN")
        self.pcan_channel.currentIndexChanged.connect(self.refresh_buttons)
        layout.addWidget(self.pcan_channel)
        inputs = QHBoxLayout()
        self.pcan_bitrate = QComboBox(accessibleName="PCAN 波特率")
        for rate in pcan_capture.BITRATES:
            self.pcan_bitrate.addItem(f"{rate // 1000} kbit/s", rate)
        self.pcan_bitrate.setCurrentIndex(self.pcan_bitrate.findData(250000))
        bitrate_label = QLabel("波特率")
        bitrate_label.setBuddy(self.pcan_bitrate)
        inputs.addWidget(bitrate_label)
        inputs.addWidget(self.pcan_bitrate)
        inputs.addStretch()
        layout.addLayout(inputs)
        hardware = QHBoxLayout()
        self.pcan_scan = self.action("识别 PCAN", "capture", self.scan_pcan)
        self.pcan_start = self.action("开始只听采集", "run", self.start_pcan, primary=True)
        self.pcan_stop = self.action("停止采集", "stop", self.cancel)
        hardware.addWidget(self.pcan_scan)
        hardware.addWidget(self.pcan_start)
        hardware.addWidget(self.pcan_stop)
        hardware.addStretch()
        layout.addLayout(hardware)
        layout.addStretch()
        return page

    def scan_pcan(self):
        try:
            channels = pcan_capture.channels()
        except (OSError, RuntimeError) as exc:
            channels = []
            message = f"读取 PCAN 设备失败 · {exc}"
        else:
            message = f"识别到 {len(channels)} 个 PCAN 通道。" if channels else "当前未识别到 PCAN。"
        with QSignalBlocker(self.pcan_channel):
            self.pcan_channel.clear()
            for channel in channels:
                state = "空闲" if channel.available else "占用"
                self.pcan_channel.addItem(f"{channel.name} · 0x{channel.handle:02X} · {state}", channel)
            if not channels:
                self.pcan_channel.addItem("暂无可显示通道")
        self.pcan_status.setText(message)
        self.refresh_buttons()

    def start_pcan(self):
        channel = self.pcan_channel.currentData()
        if channel is not None and channel.available:
            self.start_capture(pcan_config=(channel.handle, self.pcan_bitrate.currentData()))

    def start_capture(self, *, pcan_config=None):
        if self.worker is not None:
            return
        source = "PCAN 只听" if pcan_config else "DEMO 虚拟"
        folder = QFileDialog.getExistingDirectory(self, f"选择 {source} 录制输出目录")
        if not folder:
            return
        self.capture_result = None
        self.cancel_pending = False
        self.capture_counts.setText("总计 0 帧")
        self.capture_state.setText(f"正在录制 · 等待 {source} 数据…")
        self.status.setText(f"正在录制 {source} 数据…")
        self.busy.show()
        self.worker = CaptureJob(Path(folder), self, pcan_config=pcan_config)
        self.worker.progress.connect(self.capture_progress)
        self.worker.result_ready.connect(self.present_capture)
        self.worker.failed.connect(self.capture_failed)
        self.worker.finished.connect(self.completed)
        self.refresh_buttons()
        self.worker.start()

    @Slot(object)
    def capture_progress(self, stats):
        counts = stats["channels"]
        text = f'总计 {stats["recorded"]:,} 帧'
        if "1" in counts:
            text += f' · Drive {counts["0"]:,} · Range {counts["1"]:,}'
        self.capture_counts.setText(text)
        if self.capture_result is None and stats["recorded"] and not self.cancel_pending:
            self.capture_state.setText("正在录制 · 已收到报文")

    @Slot(object)
    def present_capture(self, result):
        self.capture_result = result
        stats = result.summary
        title = {"COMPLETE": "录制完成", "STOPPED": "录制已停止", "INCOMPLETE": "录制有缺口"}[stats["state"]]
        self.capture_progress(stats)
        if stats["backend"] == "pcan":
            if stats["driver_error"]:
                title = f"PCAN 读取中断 · 驱动状态 {stats['driver_error']}"
            elif not stats["recorded"] and stats["state"] != "STOPPED":
                title = "只听结束 · 未收到报文"
            detail = f'{stats["device"]} · {stats["hardware_channel"]} · {stats["bitrate"] // 1000} kbit/s'
        else:
            detail = f'队列丢帧 {stats["queue_dropped"]} · 接收超时 {stats["receive_timeouts"]}'
        self.capture_state.setText(f"{title} · {detail}\n{result.log or result.report}")
        self.status.setText(title)

    @Slot(str)
    def capture_failed(self, message):
        self.capture_state.setText(f"录制失败 · {message}")
        self.status.setText("录制失败")

    def can_replay_capture(self):
        result = self.capture_result
        if self.worker is not None or result is None or result.log is None:
            return False
        return result.summary["state"] == "COMPLETE" or result.summary["backend"] == "pcan"

    def replay_capture(self):
        if not self.can_replay_capture():
            return
        result = self.capture_result
        if result.summary["backend"] == "pcan":
            self.identify_capture_faults(result.log)
            return
        self.go("overview")
        self.start(demo_log=result.log)

    def identify_capture_faults(self, log, *, save_report=False):
        self.go("dm1")
        self.protocol_mode.setCurrentIndex(self.protocol_mode.findData("AUTO"))
        self.start_protocol(log=log, save_faults=save_report)

    def protocol_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        self.fault_result_card, result_layout = self.card("ResultHero", (10, 7, 10, 7))
        result_layout.setSpacing(4)
        self.fault_result_badge = QLabel(objectName="ResultState")
        result_layout.addWidget(self.fault_result_badge, alignment=Qt.AlignmentFlag.AlignLeft)
        self.fault_result_counts = QLabel()
        self.fault_result_title = QLabel(objectName="Subhead")
        self.fault_result_evidence = QLabel()
        for label in (self.fault_result_counts, self.fault_result_title, self.fault_result_evidence):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            result_layout.addWidget(label)
        for label in (self.fault_result_counts, self.fault_result_evidence):
            label.setProperty("muted", True)
        self.fault_result_card.hide()
        layout.addWidget(self.fault_result_card)
        self.protocol_status = QLabel("选择 BLF 或 ASC，读取日志中的协议数据。")
        self.protocol_status.setTextFormat(Qt.TextFormat.PlainText)
        self.protocol_status.setWordWrap(True)
        layout.addWidget(self.protocol_status)
        selector = QHBoxLayout()
        self.protocol_mode = QComboBox()
        for key, label in (("DM1", "J1939 DM1"), ("DM2", "J1939 DM2"),
                           ("AUTO", "自动识别故障"), ("UDS", "UDS")):
            self.protocol_mode.addItem(label, key)
        protocol_label = QLabel("协议")
        protocol_label.setBuddy(self.protocol_mode)
        selector.addWidget(protocol_label)
        selector.addWidget(self.protocol_mode)
        self.protocol_grouped = QCheckBox("全段汇总")
        self.protocol_grouped.setToolTip("按通道、源地址及 SPN/FMI 汇总全段有效报码")
        self.protocol_grouped.toggled.connect(self.refresh_j1939_view)
        selector.addWidget(self.protocol_grouped)
        selector.addStretch()
        self.protocol_lookup_button = self.action("查看匹配条目", "report", self.open_protocol_lookup)
        selector.addWidget(self.protocol_lookup_button)
        layout.addLayout(selector)
        actions = QHBoxLayout()
        self.protocol_pick = self.action("选择并读取日志", "folder", self.start_protocol, primary=True)
        self.protocol_stop = self.action("停止读取", "stop", self.cancel)
        self.protocol_save = self.action("导出 JSON", "download", self.export_protocol)
        for button in (self.protocol_pick, self.protocol_stop, self.protocol_save):
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        self.protocol_dbc_controls = QWidget()
        dbc_settings = QHBoxLayout(self.protocol_dbc_controls)
        dbc_settings.setContentsMargins(0, 0, 0, 0)
        self.protocol_dbc_button = self.action("选择车型 DBC", "folder", self.choose_protocol_dbc)
        dbc_settings.addWidget(self.protocol_dbc_button)
        self.protocol_dbc_status = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        dbc_settings.addWidget(self.protocol_dbc_status, 1)
        self.protocol_scan_toggle = QCheckBox("扫描详情")
        self.protocol_scan_toggle.hide()
        dbc_settings.addWidget(self.protocol_scan_toggle)
        self.protocol_dbc_controls.hide()
        layout.addWidget(self.protocol_dbc_controls)
        self.protocol_scan_details = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.protocol_scan_details.setProperty("muted", True)
        self.protocol_scan_details.hide()
        self.protocol_scan_toggle.toggled.connect(self.protocol_scan_details.setVisible)
        layout.addWidget(self.protocol_scan_details)
        self.uds_address = QWidget()
        addresses = QHBoxLayout(self.uds_address)
        addresses.setContentsMargins(0, 0, 0, 0)
        self.uds_request_id = QLineEdit(placeholderText="请求 CAN ID")
        self.uds_response_id = QLineEdit(placeholderText="响应 CAN ID")
        self.uds_request_id.setAccessibleName("请求 CAN ID")
        self.uds_response_id.setAccessibleName("响应 CAN ID")
        for field in (self.uds_request_id, self.uds_response_id):
            field.setMinimumWidth(90)
        self.uds_extended = QCheckBox("29 位 CAN ID")
        for control in (self.uds_request_id, self.uds_response_id, self.uds_extended):
            addresses.addWidget(control)
        self.uds_address.hide()
        layout.addWidget(self.uds_address)
        self.protocol_table = self.table(DM1_COLS)
        self.protocol_table.doubleClicked.connect(self.open_protocol_lookup)
        layout.addWidget(self.protocol_table, 1)
        self.protocol_mode.currentIndexChanged.connect(self.protocol_changed)
        return page

    def protocol_dbc_files(self):
        try:
            files = self.vehicle_store.dbc_files(self.vehicle)
        except (ValueError, OSError) as exc:
            self.protocol_dbc_status.setText(f"无法读取 DBC 配置 · {exc}")
            return ()
        self.protocol_dbc_status.setText(f"已配置 {len(files)} 个 DBC" if files else "当前车型未配置 DBC")
        self.protocol_dbc_status.setToolTip("\n".join(str(file) for file in files))
        return files

    def choose_protocol_dbc(self):
        current = self.protocol_dbc_files()
        selected, _ = QFileDialog.getOpenFileNames(
            self, f"选择 {VEHICLE_LABELS[self.vehicle]} 的 DBC 文件",
            str(current[0].parent) if current else "", "CAN Database (*.dbc)",
        )
        if not selected:
            return
        try:
            self.vehicle_store.set_dbc_files(self.vehicle, selected)
        except (OSError, ValueError) as exc:
            self.protocol_dbc_status.setText(f"无法保存 DBC 配置 · {exc}")
            return
        self.protocol_changed(self.protocol_mode.currentIndex())

    def clear_protocol_results(self):
        self.protocol_report = self.protocol_catalog = self.automatic_fault_path = None
        self.protocol_catalog_index = {}
        self.protocol_catalog_error = ""
        self.fault_result_card.hide()
        self.protocol_scan_toggle.setChecked(False)
        self.protocol_scan_toggle.hide()
        self.protocol_scan_details.clear()
        mode = self.protocol_mode.currentData()
        columns = {"UDS": UDS_COLS, "AUTO": FAULT_COLS}.get(mode)
        if columns is None:
            columns = DM1_SUMMARY_COLS if self.protocol_grouped.isChecked() else DM1_COLS
        self.set_rows(self.protocol_table, columns, [])
        self.protocol_lookup_button.setEnabled(False)

    def protocol_changed(self, _index):
        mode = self.protocol_mode.currentData()
        is_uds = mode == "UDS"
        self.uds_address.setVisible(is_uds)
        self.protocol_lookup_button.setVisible(not is_uds)
        self.protocol_grouped.setVisible(mode in ("DM1", "DM2"))
        self.protocol_dbc_controls.setVisible(mode == "AUTO")
        if mode == "AUTO":
            self.protocol_dbc_files()
        self.protocol_status.setText({
            "UDS": "填写日志中的 CAN ID。十六进制请加 0x。",
            "AUTO": "选择 BLF 或 ASC，自动识别当前和历史报码。",
        }.get(mode, "选择 BLF 或 ASC，读取日志中的 J1939 报码。"))
        self.clear_protocol_results()
        self.refresh_buttons()

    def start_protocol(self, *, log=None, save_faults=False):
        if self.worker is not None:
            return
        mode = self.protocol_mode.currentData()
        options = {}
        if mode == "AUTO":
            options["dbc_files"] = self.protocol_dbc_files()
        if mode == "UDS":
            try:
                options = {"request_id": int(self.uds_request_id.text().strip(), 0),
                           "response_id": int(self.uds_response_id.text().strip(), 0),
                           "extended": self.uds_extended.isChecked()}
            except ValueError:
                self.protocol_status.setText("填写有效的请求和响应 CAN ID。十六进制请加 0x。")
                return
        selected = str(log) if log is not None else QFileDialog.getOpenFileName(
            self, "选择离线协议日志", self.log_path.text(), "CAN logs (*.blf *.asc)",
        )[0]
        if not selected:
            return
        self.clear_protocol_results()
        if save_faults and mode == "AUTO":
            self.automatic_fault_path = Path(selected).with_name("faults.json")
        self.protocol_status.setText("正在自动识别故障…" if mode == "AUTO" else f"正在读取 {mode}…")
        self.status.setText("正在读取离线协议日志…")
        self.start_inspection(selected, PROTOCOL_READERS[mode], options, self.present_protocol,
                              self.protocol_failed, self.show_protocol_cancelled)

    def start_inspection(self, selected, reader, options, ready, failed, cancelled):
        self.cancel_pending = False
        self.busy.show()
        self.worker = FileInspectionJob(Path(selected), reader, options, self)
        self.worker.result_ready.connect(ready)
        self.worker.cancelled.connect(cancelled)
        self.worker.failed.connect(failed)
        self.worker.finished.connect(self.completed)
        self.refresh_buttons()
        self.worker.start()

    @Slot()
    def show_protocol_cancelled(self):
        self.protocol_status.setText("读取已停止。")
        self.status.setText("协议读取已停止。")

    @Slot(str)
    def protocol_failed(self, message):
        if self.cancel_pending:
            self.show_protocol_cancelled()
            return
        self.protocol_status.setText(f"读取失败 · {message}")
        self.status.setText("协议读取失败。")

    @Slot(object)
    def present_protocol(self, data):
        if self.cancel_pending:
            self.show_protocol_cancelled()
            return
        self.protocol_report = data
        stats = data["stats"]
        if data["protocol"] == "UDS":
            self.present_uds(data)
        else:
            self.present_j1939()
        self.status.setText(f'读取完成 · 已扫描 {stats["scanned_frames"]:,} 帧')

    def present_j1939(self):
        self.protocol_catalog_error = ""
        try:
            catalog = self.vehicle_store.load(self.vehicle)
        except (OSError, ValueError) as exc:
            catalog = None
            self.protocol_catalog_error = f"故障码表读取失败 · {exc}"
        self.protocol_catalog = catalog
        self.protocol_catalog_index = catalog.j1939_index() if catalog else {}
        if self.protocol_report["protocol"] == "J1939_AUTO":
            self.present_automatic_faults()
        else:
            self.refresh_j1939_view()

    def protocol_match_label(self, pair):
        if None in pair:
            return "旧转换方式"
        if self.protocol_catalog is None:
            return "故障码表不可用"
        candidates = self.protocol_catalog_index.get(pair, ())
        if not candidates:
            return "表中无匹配"
        if len(candidates) == 1:
            return candidates[0].description or "已匹配 · 表中无描述"
        return f"{len(candidates)} 条候选"

    def j1939_preview_rows(self, preview):
        for message, code in preview:
            pair = code["spn"], code["fmi"]
            spn, fmi = (value if value is not None else "—" for value in pair)
            frames = message["frame_sequences"]
            location = str(frames[0]) if len(frames) == 1 else f"{frames[0]} … {frames[-1]}"
            occurrence = code["occurrence"]
            yield (spn, fmi, self.protocol_match_label(pair),
                   f'{int(message["start_ns"])/1e9:.6f}', message["channel"],
                   f'0x{message["source_address"]:02X}', message["transport"],
                   occurrence if occurrence is not None else "—", location)

    def j1939_summary_rows(self, groups):
        for group in groups:
            pair = group["spn"], group["fmi"]
            first, last = group["first"], group["last"]
            yield (*pair, self.protocol_match_label(pair), group["reports"], group["channel"],
                   f'0x{group["source_address"]:02X}',
                   f'{int(first["start_ns"])/1e9:.6f}', f'{int(last["start_ns"])/1e9:.6f}',
                   ", ".join(map(str, first["frame_sequences"])), ", ".join(map(str, last["frame_sequences"])))

    def set_protocol_rows(self, columns, rows):
        self.set_rows(self.protocol_table, columns, rows)
        self.protocol_table.selectionModel().currentChanged.connect(self.refresh_protocol_lookup)
        if rows:
            self.protocol_table.selectRow(0)
        self.refresh_protocol_lookup()

    def protocol_row_pair(self, row):
        return row[3:5] if self.protocol_mode.currentData() == "AUTO" else row[:2]

    def protocol_catalog_status(self, rows):
        vehicle = VEHICLE_LABELS[self.vehicle]
        if self.protocol_catalog_error:
            return f"{vehicle} · {self.protocol_catalog_error}"
        if self.protocol_catalog is None:
            return f"{vehicle} · 暂无故障码表，可从「车型资料」导入。"
        matched = sum(self.protocol_row_pair(row) in self.protocol_catalog_index for row in rows)
        return f"{vehicle} · {self.protocol_catalog.source} · 当前列表 {matched:,}/{len(rows):,} 匹配"

    def present_automatic_faults(self):
        report = self.protocol_report
        current, history = (report["reports"][kind] for kind in ("DM1", "DM2"))
        j1939_rows = {}
        lines = [f'{report["source"]} · 已扫描 {report["stats"]["scanned_frames"]:,} 帧']
        for kind, section, label in (("DM1", current, "当前报码"), ("DM2", history, "历史报码")):
            stats, summary = section["stats"], section["dtc_summary"]
            count = stats[f"{kind.lower()}_messages"]
            groups = summary["groups"]
            j1939_rows[kind] = [(row[2], label, row[3], *row[:2], *row[4:])
                               for row in self.j1939_summary_rows(groups)]
            if count:
                lines.append(f"{kind} {label} {len(groups):,} 组 · 收到 {count:,} 条报文")
            elif kind == "DM1":
                lines.append("未解出有效 DM1 · 当前报码状态未知")
            else:
                lines.append("未解出有效 DM2")
            unread = stats["legacy_dtcs"] + stats[f"unavailable_{kind.lower()}"]
            issues = sum(stats["issues"].values())
            if unread or issues or summary["omitted_reports"]:
                lines.append(f'{kind} 无法解读 {unread:,} 条 · 传输或格式异常 {issues:,} 条'
                             f' · 未入组 {summary["omitted_reports"]:,} 次')
        capture_quality = report["stats"].get("capture_quality", {})
        if capture_quality.get("state") in ("STOPPED", "INCOMPLETE"):
            lines.append("识别范围为已保存的录制片段。")
        lines.append(self.protocol_catalog_status(j1939_rows["DM1"] + j1939_rows["DM2"]))
        dbc = report["dbc_faults"]
        dbc_rows = []
        if dbc["error"]:
            lines.append(f'DBC 未能加载 · {dbc["error"]}')
        elif dbc["files"]:
            lines.append(f'DBC 故障信号 {len(dbc["groups"]):,} 组 · 匹配 {dbc["matched_frames"]:,} 帧'
                         f' · 冲突跳过 {dbc["ambiguous_frames"]:,} 帧 · 解码异常 {dbc["decode_errors"]:,} 帧')
            if dbc["omitted_reports"]:
                lines.append(f'DBC 汇总达到上限 · 未入组 {dbc["omitted_reports"]:,} 次')
            for group in dbc["groups"]:
                first, last = group["first"], group["last"]
                dbc_rows.append((f'{group["description"]} · {group["state"]}', "DBC 故障信号",
                                 group["reports"], "—", "—", group["channel"], group["can_id"],
                                 f'{int(first["start_ns"])/1e9:.6f}', f'{int(last["start_ns"])/1e9:.6f}',
                                 str(first["frame_sequences"][0]), str(last["frame_sequences"][0])))
        self.show_fault_result(len(j1939_rows["DM1"]), len(dbc_rows), len(j1939_rows["DM2"]),
                               observed=bool(current["stats"]["dm1_messages"] or dbc["matched_frames"]))
        self.set_protocol_rows(FAULT_COLS, j1939_rows["DM1"] + dbc_rows + j1939_rows["DM2"])
        if self.automatic_fault_path is not None:
            try:
                payload = self.automatic_fault_export(report)
                atomic_write(self.automatic_fault_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            except OSError as exc:
                lines.append(f"自动保存报告失败 · {exc}。可点击「导出 JSON」重试。")
            else:
                lines.append("故障结果已保存到录制目录的 faults.json。")
        self.protocol_status.setText(lines[0])
        self.protocol_scan_details.setText("\n".join(lines[1:]))
        self.protocol_scan_toggle.show()

    def show_fault_result(self, current, dbc, historical, *, observed):
        if current or dbc:
            title, tone = "识别到故障信息", "triggered"
        elif historical:
            title, tone = "识别到历史报码", "unknown"
        elif observed:
            title, tone = "本段未识别到故障", "idle"
        else:
            title, tone = "故障状态未知", "unknown"
        self.fault_result_badge.setText(title)
        self.fault_result_badge.setProperty("tone", tone)
        self.repolish(self.fault_result_badge)
        self.fault_result_counts.setText(f"当前报码 {current:,} 组 · DBC 故障信号 {dbc:,} 组 · 历史报码 {historical:,} 组")
        self.fault_result_card.show()

    def refresh_fault_detail(self):
        model = self.protocol_table.model()
        if self.fault_result_card.isHidden() or model.headers != FAULT_COLS:
            return
        index = self.protocol_table.currentIndex()
        self.fault_result_title.setVisible(index.isValid())
        self.fault_result_evidence.setVisible(index.isValid())
        if not index.isValid():
            self.fault_result_title.clear()
            self.fault_result_evidence.clear()
            return
        title, kind, reports, spn, fmi, channel, address, first_s, last_s, first, last = (
            model.rows[index.row()]
        )
        origin = f"CAN ID {address}" if kind == "DBC 故障信号" else f"SPN {spn} / FMI {fmi} · 源地址 {address}"
        first_frame = first.split(",", 1)[0]
        last_frame = last.split(",", 1)[0]
        last_label = "末次首帧" if "," in last else "末帧"
        self.fault_result_title.setText(title)
        self.fault_result_evidence.setText(
            f"{kind} · {origin} · 通道 {channel} · {reports:,} 条\n"
            f"首帧 {first_frame}（{float(first_s):g} s） · {last_label} {last_frame}（{float(last_s):g} s）"
        )

    def refresh_j1939_view(self):
        data = self.protocol_report
        if data is None or "dtc_summary" not in data:
            return
        grouped = self.protocol_grouped.isChecked()
        summary = data["dtc_summary"]
        if grouped:
            rows = list(self.j1939_summary_rows(summary["groups"]))
            columns = DM1_SUMMARY_COLS
        else:
            rows = list(self.j1939_preview_rows(j1939_preview(data)))
            columns = DM1_COLS
        self.set_protocol_rows(columns, rows)
        stats = data["stats"]
        family = data["protocol"].rsplit("_", 1)[-1]
        issue_count = sum(stats["issues"].values())
        line = (f'{data["source"]} · {family} {stats[f"{family.lower()}_messages"]:,} 条'
                f' · 已解码报码 {stats["decoded_dtcs"]:,} 条 · 传输或格式异常 {issue_count:,} 条')
        if grouped:
            line += f"\n全段有效报码汇总 · {len(rows):,} 组"
            if summary["omitted_reports"]:
                line += f' · 达到分组上限，另有 {summary["omitted_reports"]:,} 次报码未入组'
        elif not rows:
            line += "\n本段未解出可显示的故障条目。"
        if not grouped and (stats["message_preview_omitted"] or len(rows) == DM1_ROW_LIMIT):
            line += "\n逐条预览有上限，可切换全段汇总。"
        if stats["legacy_dtcs"]:
            line += "\n旧转换方式保留原始字节，可在 JSON 中查看。"
        self.protocol_status.setText(f"{line}\n{self.protocol_catalog_status(rows)}")

    def selected_protocol_matches(self):
        index = self.protocol_table.currentIndex()
        if self.worker is None and index.isValid() and self.protocol_catalog_index:
            pair = self.protocol_row_pair(self.protocol_table.model().rows[index.row()])
            return self.protocol_catalog_index.get(pair, ())
        return ()

    def refresh_protocol_lookup(self):
        self.protocol_lookup_button.setEnabled(bool(self.selected_protocol_matches()))
        self.refresh_fault_detail()

    def open_protocol_lookup(self):
        candidates = self.selected_protocol_matches()
        if candidates:
            snapshot = self.protocol_catalog.model_copy(update={"faults": candidates})
            self.open_vehicle_catalog(snapshot=snapshot)

    def present_uds(self, data):
        rows = []
        for message in data["messages"]:
            service = message["service"]
            frame_numbers = message["frame_sequences"]
            frames = str(frame_numbers[0]) if len(frame_numbers) == 1 else f"{frame_numbers[0]} … {frame_numbers[-1]}"
            details = message.get("details", {})
            if "nrc" in details:
                description = f'NRC 0x{details["nrc"]:02X}'
            elif "did" in details:
                description = f'DID 0x{details["did"]:04X} · {details["data_hex"][:24]}'
            elif "dtc_count" in details:
                description = f'DTC {details["dtc_count"]} 条'
            elif "dtcs" in details:
                description = "、".join(row["dtc"] for row in details["dtcs"][:8]) or "响应列表为空"
            else:
                description = "—"
            rows.append((f'{int(message["start_ns"])/1e9:.6f}', message["channel"],
                         fmt_id(message["can_id"], data["addressing"]["extended_can_id"]),
                         f"0x{service:02X}" if service is not None else "—",
                         UDS_STATES.get(message["state"], message["state"]), description, frames))
        self.set_rows(self.protocol_table, UDS_COLS, rows)
        stats = data["stats"]
        states = stats["states"]
        line = (f'{data["source"]} · UDS 事件 {sum(states.values()):,} 条'
                f' · 正常响应 {states.get("POSITIVE_RESPONSE", 0):,} 条'
                f' · 负响应 {states.get("NEGATIVE_RESPONSE", 0):,} 条')
        if not rows:
            line += "\n该 CAN ID 对在日志中未解析出 UDS 事件。"
        if stats["message_preview_omitted"]:
            line += "\n界面仅预览部分事件。"
        self.protocol_status.setText(line)

    def j1939_export(self, report):
        catalog = self.protocol_catalog
        preview = list(j1939_preview(report))
        groups = report["dtc_summary"]["groups"]
        pairs = dict.fromkeys((item["spn"], item["fmi"]) for item in groups)
        pairs.update(dict.fromkeys((code["spn"], code["fmi"]) for _, code in preview))
        matched = {pair: self.protocol_catalog_index[pair] for pair in pairs if pair in self.protocol_catalog_index}
        lookup = {
            "vehicle": self.vehicle, "workbook": catalog.source if catalog else None,
            "sha256": catalog.sha256 if catalog else None, "preview_rows": len(preview),
            "summary_groups": len(groups),
            "matches": [
                {"spn": spn, "fmi": fmi, "candidates": [
                    fault.model_dump(include={"sheet", "row", "ecu", "codes", "description"})
                    for fault in candidates
                ]}
                for (spn, fmi), candidates in matched.items()
            ],
        }
        return {**report, "catalog_lookup": lookup}

    def automatic_fault_export(self, report):
        return {**report, "reports": {name: self.j1939_export(data) for name, data in report["reports"].items()}}

    def export_protocol(self):
        if self.protocol_report is None:
            return
        report = self.protocol_report
        family = report["protocol"].rsplit("_", 1)[-1].lower()
        if family in ("dm1", "dm2"):
            report = self.j1939_export(report)
        elif family == "auto":
            report = self.automatic_fault_export(report)
            family = "faults"
        self.export_inspection(report, "选择协议报告输出目录", family)

    def export_inspection(self, report, title, name):
        if self.worker is not None or report is None:
            return
        folder = QFileDialog.getExistingDirectory(self, title)
        if not folder:
            return
        try:
            target = Path(tempfile.mkdtemp(prefix=f"CraneDiag-{name}-", dir=folder)) / f"{name}.json"
            atomic_write(target, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        except OSError as exc:
            self.status.setText(f"导出失败 · {exc}")
        else:
            self.status.setText(f"已导出 {target}")

    def refresh_buttons(self):
        working = self.worker is not None
        stoppable = working and not self.cancel_pending
        self.vehicle_choice.setEnabled(not working)
        self.vehicle_catalog.setEnabled(not working)
        self.advanced.setEnabled(not working)
        self.run_button.setEnabled(not working)
        self.demo_button.setEnabled(not working)
        self.cancel_button.setEnabled(stoppable)
        self.save_button.setEnabled(not working and self.result is not None)
        self.open_button.setEnabled(not working and self.report_path is not None)
        self.evidence_button.setEnabled(not working and self.result is not None)
        if self.edition.engineering:
            self.multi_demo_button.setEnabled(not working)
            reader = self.worker.reader if isinstance(self.worker, FileInspectionJob) else None
            self.capture_button.setEnabled(not working)
            self.pcan_scan.setEnabled(not working)
            self.pcan_channel.setEnabled(not working)
            self.pcan_bitrate.setEnabled(not working)
            port = self.pcan_channel.currentData()
            self.pcan_start.setEnabled(not working and port is not None and port.available)
            capturing = isinstance(self.worker, CaptureJob)
            pcan_capturing = capturing and self.worker.pcan_config is not None
            self.pcan_stop.setEnabled(stoppable and pcan_capturing)
            self.capture_stop.setEnabled(stoppable and capturing and not pcan_capturing)
            self.capture_replay.setEnabled(self.can_replay_capture())
            self.protocol_mode.setEnabled(not working)
            self.protocol_dbc_controls.setEnabled(not working)
            self.protocol_grouped.setEnabled(not working)
            self.uds_address.setEnabled(not working)
            self.protocol_pick.setEnabled(not working)
            self.protocol_stop.setEnabled(stoppable and reader in PROTOCOL_READERS.values())
            self.protocol_save.setEnabled(not working and self.protocol_report is not None)
            self.refresh_protocol_lookup()
            self.traffic_pick.setEnabled(not working)
            self.traffic_stop.setEnabled(stoppable and reader is traffic.inspect_traffic)
            self.traffic_save.setEnabled(not working and self.traffic_report is not None)
            self.traffic_channel.setEnabled(self.traffic_report is not None)
            self.traffic_id.setEnabled(self.traffic_report is not None)
            self.timing_inputs.setEnabled(not working)
            self.timing_run.setEnabled(not working)
            self.timing_demo.setEnabled(not working)
            self.timing_stop.setEnabled(stoppable and reader is timing.inspect_timing)
            self.timing_save.setEnabled(not working and self.timing_report is not None)

    def set_result_state(self, text, tone="idle"):
        self.state_label.setText(text)
        self.state_label.setProperty("tone", tone)
        self.repolish(self.state_label)

    @staticmethod
    def repolish(widget):
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)
        widget.update()

    def clear_diagnosis(self):
        self.result = self.report_path = None
        self.cancel_pending = False
        self.finding_choice.clear()
        self.finding_bar.hide()
        self.set_frame_preview([])
        self.set_rows(self.evidence, EVID_COLS, [])
        self.signal_choice.clear()
        self.graph.clear()
        for item in self.metrics:
            item.setText("—")

    def start(self, *, rule_set=None, demo_log=None):
        if self.worker is not None:
            return
        self.clear_diagnosis()
        self.summary.setText("正在准备本次诊断")
        self.set_result_state("处理中", "working")
        self.cause.setText("结果将在离线回放完成后显示。")
        self.report_info.setText("本次诊断还没有生成报告。")
        self.next_step.setText("可以取消正在运行的诊断。")
        self.refresh_buttons()
        src, cfg = self.log_path.text().strip(), self.cfg_path.text().strip()
        version = (self.version.text().strip() or None) if self.edition.engineering else None
        if not self.edition.engineering:
            cfg = str(self.default_config)
        if demo_log is not None:
            src, cfg, version = str(demo_log), str(resource_root() / "profiles/demo"), None
        if not src or not cfg:
            self.status.setText("请先选择配置目录和日志文件。")
            self.set_result_state("等待导入")
            self.summary.setText("导入一份日志，开始离线诊断。")
            self.cause.setText("当前仅支持已验证的 DEMO 合成配置。")
            self.next_step.setText("可试跑合成样例，查看结论与证据。")
            return
        self.status.setText("正在回放 DEMO 合成数据…" if demo_log is not None else "正在后台读取并诊断…")
        self.busy.show()
        self.worker = Job(Path(cfg), Path(src), version, self, rule_set=rule_set)
        self.worker.progress.connect(self.report_progress)
        self.worker.result_ready.connect(self.present)
        self.worker.failed.connect(self.report_error)
        self.worker.cancelled.connect(self.report_cancelled)
        self.worker.finished.connect(self.completed)
        self.refresh_buttons()
        self.worker.start()

    @Slot(int)
    def report_progress(self, count):
        if not self.cancel_pending:
            self.status.setText(f"正在处理：已读 {count:,} 帧…")

    @Slot(str)
    def report_error(self, msg):
        if self.cancel_pending:
            self.report_cancelled()
        else:
            self.status.setText(f"诊断失败：{msg}")
            self.set_result_state("读取失败", "error")
            self.summary.setText("未生成诊断结论")
            self.cause.setText("请检查日志格式和配置，再试一次。")
            self.next_step.setText("核对底部的错误详情，确认选中了对应的日志和配置。")

    @Slot()
    def report_cancelled(self):
        self.status.setText("本次诊断已取消，未生成报告。")
        self.set_result_state("已取消")
        self.summary.setText("未生成诊断结论")
        self.cause.setText("可以重新选择日志或再次诊断。")
        self.next_step.setText("重新开始后会从日志开头读取。")

    def cancel(self):
        if self.worker is not None:
            self.cancel_pending = True
            self.worker.requestInterruption()
            self.refresh_buttons()
            self.status.setText("正在取消…")

    @Slot()
    def completed(self):
        auto_log = None
        if isinstance(self.worker, CaptureJob) and self.worker.pcan_config is not None and self.capture_result:
            auto_log = self.capture_result.log
        self.worker.deleteLater()
        self.worker = None
        self.busy.hide()
        self.refresh_buttons()
        if self.close_pending:
            self.close()
        elif auto_log is not None:
            self.identify_capture_faults(auto_log, save_report=True)

    @Slot(object)
    def present(self, result):
        if self.close_pending or self.cancel_pending:
            self.status.setText("本次诊断已取消，未生成报告。")
            return
        self.result = result
        findings = result.report.get("findings", [result.report["finding"]])
        with QSignalBlocker(self.finding_choice):
            self.finding_choice.clear()
            for finding in findings:
                self.finding_choice.addItem(f'{finding["name"]} · {DISPLAY[finding["state"]]}', finding)
        self.sync_navigation(self.tabs.currentIndex())
        self.report_info.setText(f'{result.report["session"]["source"]} · {len(findings)} 条规则 · DEMO 合成数据。')
        self.metrics[0].setText(f"{result.read:,}")
        self.metrics[2].setText(f'{result.report["session"]["elapsed_ns"]/1e9:.2f} s')
        self.status.setText(
            f"诊断完成。共读 {result.read:,} 帧，预览 {len(result.frames):,} 帧，核验 {len(findings)} 条规则。"
        )
        self.set_frame_preview(result.frames)
        for alias in sorted(result.samples):
            self.signal_choice.addItem(alias)
        self.graph_note.setText(
            "曲线只连接有效期内的样点，竖线标出当前规则的事件。" +
            (" 信号预览达到样点上限，未显示尾段。" if result.sample_limited else "")
        )
        self.render_finding()

    def render_finding(self):
        f = self.finding_choice.currentData()
        if f is None:
            return
        extra = ""
        if f["reason"] == "VERSION_MISMATCH":
            extra = "  ·  软件版本与配置不匹配"
        elif f["reason"] == "CAPTURE_INCOMPLETE":
            extra = "  ·  录制未完整，无法判定"
        self.set_result_state(DISPLAY[f["state"]], RESULT_TONE[f["state"]])
        self.summary.setText(f["name"])
        self.cause.setText(
            f'{DISPLAY[f["cause_state"]]}{extra}'
            + (f' · {f["candidate"]}' if f["state"] == "TRIGGERED" and f["cause_state"] == "SUPPORTED" else "")
        )
        if f["state"] == "UNKNOWN" or f["cause_state"] == "INSUFFICIENT":
            guidance = "先核对缺失或过期数据，再判断原因。"
        elif f["state"] == "NOT_TRIGGERED":
            guidance = "可查看证据，核对当前规则在日志窗口内的判定。"
        else:
            guidance = "打开诊断证据，核对结论对应的原始帧和信号。"
        self.next_step.setText(guidance)
        self.metrics[1].setText(str(len({item["frame_seq"] for item in f["evidence"]})))
        self.set_rows(self.evidence, EVID_COLS, [(e["frame_seq"], f'{e["t_ns"]/1e9:.6f}',
                    e["bus"], e["alias"], e["value"], e["unit"] or "") for e in f["evidence"]])
        self.plot_signal(self.signal_choice.currentIndex())

    def plot_signal(self, _index):
        self.graph.clear()
        if self.result is None or not self.signal_choice.currentText():
            return
        alias = self.signal_choice.currentText()
        meta = self.result.metadata[alias]
        points = self.result.samples[alias]
        x, y = chart_series(points, meta["max_age_ms"] * 1_000_000, hold=meta["binary"])
        self.graph.setLabel("left", alias, units=meta["unit"])
        self.graph.getAxis("left").setTicks([[(0, "0"), (1, "1")]] if meta["binary"] else None)
        self.graph.plot([v / 1e9 for v in x], y, connect="finite",
                        pen=pg.mkPen(palette(self.theme_name)["line"], width=2))
        finding = self.finding_choice.currentData() or self.result.report["finding"]
        event = finding["event_t_ns"]
        if event is not None:
            self.graph.addLine(x=event / 1e9, pen=pg.mkPen(palette(self.theme_name)["alert"], width=2))

    def locate_evidence(self):
        ix = self.evidence.currentIndex()
        if not self.edition.engineering or not ix.isValid() or self.result is None:
            return
        seq = self.evidence.model().rows[ix.row()][0]
        rows = self.frame_rows
        match = next((i for i, row in enumerate(rows) if row[0] == seq), None)
        if match is None:
            match = len(rows)
            self.set_frame_preview([*rows, self.result.evidence_frames[seq]])
        else:
            self.clear_frame_filters()
        self.go("frames")
        self.frame_workspace.setCurrentWidget(self.frame_preview)
        model_index = self.frames.model().index(match, 0)
        self.frames.setCurrentIndex(model_index)
        self.frames.scrollTo(model_index)

    def export_to(self, folder):
        if self.result is None:
            raise ValueError("没有可导出的报告")
        export(folder, self.result.report)
        self.report_path = folder / "report.html"
        self.refresh_buttons()
        return self.report_path

    def choose_export(self):
        dest = QFileDialog.getExistingDirectory(self, "选择报告导出目录")
        if not dest:
            return
        try:
            folder = Path(dest)
            actual = Path(tempfile.mkdtemp(prefix="CraneDiag-", dir=folder))
            self.export_to(actual)
            self.status.setText(f"已导出到：{actual}")
        except (OSError, ValueError) as exc:
            self.status.setText(f"导出失败：{exc}")

    def open_report(self):
        if self.report_path and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.report_path.resolve()))):
            self.status.setText(f"无法打开报告：{self.report_path}")

    def closeEvent(self, event):
        if self.worker is not None:
            self.close_pending = True
            self.cancel()
            event.ignore()
        else:
            if self.settings is not None:
                self.settings.sync()
            super().closeEvent(event)


def launch(config, *, edition=ENGINEERING, smoke_report=None):
    app = QApplication.instance() or QApplication(sys.argv[:1])
    if not edition.engineering:
        from .service_desktop import launch_service

        return launch_service(app, smoke_report)
    settings = QSettings("CraneDiag", f"CraneDiag-{edition.key}")
    window = MainWindow(config, edition=edition, settings=settings)
    app.setWindowIcon(window.windowIcon())
    window.show()
    if smoke_report is not None:
        timer = QTimer(window)
        timer.setInterval(25)
        running_ms = 0

        def smoke():
            nonlocal running_ms
            running_ms += 25
            if window.worker is not None:
                if running_ms >= 15_000:
                    window.cancel()
                return
            timer.stop()
            try:
                assert window.result.report["finding"]["state"] == "TRIGGERED"
                window.export_to(smoke_report)
            except Exception:
                app.exit(3)
            else:
                app.exit(0)

        window.open_demo()
        timer.timeout.connect(smoke)
        timer.start()
    return app.exec()
