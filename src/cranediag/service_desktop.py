"""Single-window service capture and fault review."""

import json
from pathlib import Path
from tempfile import mkdtemp

from PySide6.QtCore import QSettings, QSignalBlocker, QSize, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMainWindow,
    QPushButton, QSpinBox, QTableView, QTabWidget, QVBoxLayout, QWidget,
)

from . import __version__, dm1, pcan_capture, symptoms, tsmaster_capture
from .desktop import FileInspectionJob, Table
from .desktop_style import APP_ICON, icon, palette, stylesheet
from .editions import resource_root
from .storage import atomic_write
from .vehicles import VEHICLE_LABELS, VehicleStore

FAULT_HEADERS = ("类型", "故障内容", "来源", "次数", "首帧")
FRAME_HEADERS = ("帧号", "时间 (s)", "通道", "CAN ID", "方向", "数据 (HEX)")
SYMPTOM_HEADERS = ("尝试", "信号与步骤", "预期", "实际", "帧号")


def devices():
    available, errors = [], []
    for backend, scan in (("PCAN", pcan_capture.channels), ("TSMaster", tsmaster_capture.devices)):
        try:
            available.extend(scan())
        except (AttributeError, RuntimeError, OSError) as exc:
            errors.append(f"{backend} · {exc}")
    return available, errors


def inspect_log(log, *, cancelled):
    preview, dbc_files, notes = [], [], []
    store = VehicleStore()
    for vehicle in VEHICLE_LABELS:
        try:
            dbc_files.extend(file for file in store.dbc_files(vehicle) if file.is_file())
        except (OSError, ValueError):
            notes.append("部分本机 DBC 配置无法读取")
    report = dm1.inspect_faults(log, cancelled=cancelled, dbc_files=tuple(dict.fromkeys(dbc_files)), preview=preview)
    rows = [[], [], []]
    selected = (rows[0], rows[2])
    for (kind, label), group_rows in zip((("DM1", "当前报码"), ("DM2", "历史报码")), selected, strict=True):
        for entry in report["reports"][kind]["dtc_summary"]["groups"]:
            group_rows.append((label, f'SPN {entry["spn"]} / FMI {entry["fmi"]}',
                               f'{entry["channel"]} · 0x{entry["source_address"]:02X}',
                               entry["reports"], entry["first"]["frame_sequences"][0]))
    dbc = report["dbc_faults"]
    for entry in dbc["groups"]:
        rows[1].append(("DBC 故障信号", f'{entry["description"]} · {entry["state"]}',
                        f'{entry["channel"]} · {entry["can_id"]}', entry["reports"],
                        entry["first"]["frame_sequences"][0]))
    if dbc["error"]:
        notes.append(f'DBC 读取失败 · {dbc["error"]}')
    if dbc["ambiguous_frames"]:
        notes.append(f'已跳过 {dbc["ambiguous_frames"]:,} 帧存在定义冲突的 DBC 报文')
    frame_rows = [(f.sequence, f"{f.t_ns / 1e9:.6f}", f.channel, f"0x{f.arbitration_id:X}",
                   "RX" if f.is_rx else "TX", f.data.hex(" ").upper()) for f in preview]
    return report, rows, frame_rows, notes


class Receiver(QThread):
    progress = Signal(object)
    result_ready = Signal(object)
    failed = Signal(str)

    def __init__(self, folder, device, bitrate, channel, parent, *, symptom=None):
        super().__init__(parent)
        self.folder, self.device, self.bitrate, self.channel = folder, device, bitrate, channel
        self.symptom = symptom

    def run(self):
        options = {"progress": self.progress.emit, "cancelled": self.isInterruptionRequested, "symptom": self.symptom}
        try:
            if isinstance(self.device, pcan_capture.Channel):
                result = pcan_capture.record(self.folder, self.device.handle, self.bitrate, duration=None, **options)
            else:
                result = tsmaster_capture.record(self.folder, self.device, self.bitrate, channel=self.channel, **options)
        except (AttributeError, OSError, RuntimeError, ValueError) as exc:
            self.failed.emit(str(exc))
        else:
            self.result_ready.emit(result)


class ServiceWindow(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.settings = settings
        folder = settings.value("save_dir", "", type=str) if settings is not None else ""
        self.folder = Path(folder) if folder and Path(folder).is_dir() else None
        self.worker = self.capture_result = self.report_target = None
        self.source_log = self.source_hash = self.source_note = self.auto_symptom = self.pending_symptom = None
        self.symptom_evidence = []
        self.close_pending = self.stopping = False
        self.action_icons = {}
        self.setWindowTitle("CraneDiag | 售后版")
        service_icon = APP_ICON.with_name("cranediag-service.ico")
        self.setWindowIcon(QIcon(str(service_icon if service_icon.is_file() else APP_ICON)))
        self.resize(900, 620)
        self.setMinimumSize(610, 460)

        root = QWidget(objectName="Shell")
        column = QVBoxLayout(root)
        column.setContentsMargins(22, 18, 22, 16)
        column.setSpacing(10)
        title = QHBoxLayout()
        title.addWidget(QLabel("CraneDiag 售后版", objectName="Title"))
        title.addStretch()
        title.addWidget(QLabel(f"v{__version__}", objectName="Build"))
        self.theme_button = QPushButton()
        self.theme_button.setIconSize(QSize(17, 17))
        self.theme_button.clicked.connect(self.toggle_theme)
        title.addWidget(self.theme_button)
        column.addLayout(title)

        self.device = QComboBox(accessibleName="CAN 盒")
        self.device.currentIndexChanged.connect(self.refresh_controls)
        self.device.addItem("正在识别 CAN 盒")
        self.bitrate = QComboBox(accessibleName="波特率")
        for rate in pcan_capture.BITRATES:
            self.bitrate.addItem(f"{rate // 1000} kbit/s", rate)
        self.bitrate.setCurrentIndex(self.bitrate.findData(500000))
        self.channel = QSpinBox(objectName="ServiceChannel", accessibleName="设备通道")
        self.channel.setRange(1, 8)
        self.channel.setPrefix("通道 ")
        self.scan_button = self.button("刷新设备", "capture", self.scan)
        devices_row = QHBoxLayout()
        devices_row.addWidget(self.device, 1)
        for widget in (self.channel, self.bitrate, self.scan_button):
            devices_row.addWidget(widget)
        column.addLayout(devices_row)

        symptom_entry = QHBoxLayout()
        label = QLabel("故障现象（可选）")
        self.capture_symptom = QComboBox(editable=True, accessibleName="采集前故障现象")
        self.capture_symptom.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.add_symptom_options(self.capture_symptom)
        self.capture_symptom.setCurrentIndex(-1)
        self.capture_symptom.lineEdit().setPlaceholderText("输入现场现象，或从列表选择")
        label.setBuddy(self.capture_symptom)
        symptom_entry.addWidget(label)
        symptom_entry.addWidget(self.capture_symptom, 1)
        column.addLayout(symptom_entry)
        self.symptom_hint = QLabel(wordWrap=True)
        self.symptom_hint.setProperty("muted", True)
        self.symptom_hint.hide()
        column.addWidget(self.symptom_hint)
        self.capture_symptom.currentTextChanged.connect(self.update_symptom_hint)

        self.capture_button = self.button("开始采集", "capture", self.toggle_capture, primary=True)
        self.open_button = self.button("打开报文分析", "folder", self.open_log)
        self.folder_button = self.button("保存位置", "save", self.choose_folder)
        actions = QHBoxLayout()
        for button in (self.capture_button, self.open_button, self.folder_button):
            actions.addWidget(button)
        actions.addStretch()
        column.addLayout(actions)
        self.path_label = QLabel(textFormat=Qt.TextFormat.PlainText, wordWrap=True)
        self.path_label.setProperty("muted", True)
        column.addWidget(self.path_label)
        self.show_folder()

        self.result_title = QLabel("等待采集或打开报文", objectName="Subhead")
        self.status = QLabel(textFormat=Qt.TextFormat.PlainText, wordWrap=True)
        column.addWidget(self.result_title)
        column.addWidget(self.status)
        self.fault_table = self.table(FAULT_HEADERS, 1)
        self.frame_table = self.table(FRAME_HEADERS, 5)
        self.tabs = QTabWidget(objectName="ServiceResults")
        self.tabs.addTab(self.fault_table, "故障结果")
        self.tabs.addTab(self.frame_table, "原始报文")
        self.symptom_page = self.make_symptom_page()
        self.tabs.addTab(self.symptom_page, "按现象反查")
        column.addWidget(self.tabs, 1)
        self.setCentralWidget(root)
        saved_theme = settings.value("theme", "light", type=str) if settings is not None else "light"
        self.set_theme("dark" if saved_theme == "dark" else "light")
        self.refresh_controls()
        QTimer.singleShot(0, self.scan)

    def button(self, text, symbol, handler, *, primary=False):
        button = QPushButton(text)
        button.setProperty("primary", primary)
        button.setIconSize(QSize(17, 17))
        button.clicked.connect(handler)
        self.action_icons[button] = symbol
        return button

    def set_theme(self, theme):
        self.theme_name = theme
        colors = palette(theme)
        window_palette = self.palette()
        role = QPalette.ColorRole
        for key, token in ((role.Window, "bg"), (role.Base, "panel"), (role.AlternateBase, "inset"),
                           (role.WindowText, "ink"), (role.Text, "ink"), (role.Button, "panel"),
                           (role.ButtonText, "ink"), (role.Highlight, "selected"),
                           (role.HighlightedText, "ink"), (role.ToolTipBase, "panel"),
                           (role.ToolTipText, "ink")):
            window_palette.setColor(key, QColor(colors[token]))
        self.setPalette(window_palette)
        self.setStyleSheet(stylesheet(theme))
        dark = theme == "dark"
        self.theme_button.setText("切换日间" if dark else "切换夜间")
        self.theme_button.setIcon(icon("sun" if dark else "moon", colors["ink"]))
        for button, symbol in self.action_icons.items():
            foreground = "#ffffff" if button.property("primary") else colors["ink"]
            button.setIcon(icon(symbol, foreground, disabled=colors["muted"]))

    def toggle_theme(self):
        self.set_theme("light" if self.theme_name == "dark" else "dark")
        if self.settings is not None:
            self.settings.setValue("theme", self.theme_name)
            self.settings.sync()

    def table(self, headers, stretch):
        table = QTableView()
        self.set_rows(table, headers, [])
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
        return table

    @staticmethod
    def set_rows(table, headers, rows):
        previous = table.model()
        table.setModel(Table(headers, rows, table))
        if previous is not None:
            previous.deleteLater()

    def refresh_controls(self):
        if not hasattr(self, "capture_button"):
            return
        busy = self.worker is not None
        capturing = isinstance(self.worker, Receiver)
        device = self.device.currentData()
        self.channel.setVisible(isinstance(device, tsmaster_capture.Device))
        for widget in (self.device, self.channel, self.bitrate, self.scan_button, self.open_button, self.folder_button,
                       self.capture_symptom):
            widget.setEnabled(not busy)
        self.symptom_choice.setEnabled(not busy and self.source_hash is not None)
        self.symptom_vehicle.setEnabled(not busy and self.source_hash is not None)
        self.capture_button.setEnabled((capturing and not self.stopping) or
                                       (not busy and device is not None and getattr(device, "available", True)))
        self.capture_button.setText("停止采集" if capturing else "开始采集")

    def make_symptom_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 0)
        inputs = QHBoxLayout()
        self.symptom_choice = QComboBox(accessibleName="选择要核对的故障现象")
        self.symptom_choice.addItem("选择要核对的现象", None)
        self.add_symptom_options(self.symptom_choice)
        self.symptom_choice.currentIndexChanged.connect(self.change_symptom)
        self.symptom_vehicle = QComboBox(accessibleName="用于反查的车型")
        self.symptom_vehicle.addItem("请选择车型", None)
        for year, label in VEHICLE_LABELS.items():
            self.symptom_vehicle.addItem(label, year)
        self.symptom_vehicle.currentIndexChanged.connect(self.start_symptom)
        self.symptom_vehicle.hide()
        inputs.addWidget(self.symptom_choice, 1)
        inputs.addWidget(self.symptom_vehicle)
        layout.addLayout(inputs)
        self.symptom_original = QLabel(textFormat=Qt.TextFormat.PlainText, wordWrap=True)
        self.symptom_original.hide()
        layout.addWidget(self.symptom_original)
        self.symptom_status = QLabel("采集或打开报文后可以核对现象。", textFormat=Qt.TextFormat.PlainText, wordWrap=True)
        layout.addWidget(self.symptom_status)
        self.symptom_table = self.table(SYMPTOM_HEADERS, 1)
        self.symptom_table.doubleClicked.connect(self.jump_to_symptom_frame)
        layout.addWidget(self.symptom_table, 1)
        return page

    @staticmethod
    def add_symptom_options(combo):
        combo.setMaxVisibleItems(16)
        for heading, keys in symptoms.GROUPS:
            combo.addItem(heading)
            combo.model().item(combo.count() - 1).setEnabled(False)
            for key in keys:
                combo.addItem(symptoms.SYMPTOMS[key], key)

    def update_symptom_hint(self, text):
        if not text.strip():
            self.symptom_hint.hide()
            return
        matches = symptoms.match_symptoms(text)
        if len(matches) == 1:
            message = f"停止采集后核对「{symptoms.SYMPTOMS[matches[0]]}」。"
        elif matches:
            message = "匹配多个现象。可点选一项，或先采集并保留原文。"
        else:
            message = "原文将随报文保存。可在采集后选择已有规则核对。"
        self.symptom_hint.setText(message)
        self.symptom_hint.show()

    def change_symptom(self):
        with QSignalBlocker(self.symptom_vehicle):
            self.symptom_vehicle.setCurrentIndex(0)
        self.symptom_vehicle.hide()
        if self.symptom_choice.currentData():
            self.start_symptom()
        else:
            self.set_rows(self.symptom_table, SYMPTOM_HEADERS, [])
            self.symptom_evidence = []
            self.symptom_status.setText("选择一个现象，核对当前报文。")

    def start_symptom(self):
        key = self.symptom_choice.currentData()
        if not key or self.source_hash is None or self.worker is not None:
            return
        options = {"symptom": key, "vehicle": self.symptom_vehicle.currentData()}
        self.set_rows(self.symptom_table, SYMPTOM_HEADERS, [])
        self.symptom_evidence = []
        self.symptom_status.setText(f"正在核对「{symptoms.SYMPTOMS[key]}」…")
        self.start_job(FileInspectionJob(self.source_log, symptoms.inspect, options, self),
                       self.show_symptom, failed=self.symptom_status.setText)

    @Slot(object)
    def show_symptom(self, report):
        if self.close_pending:
            return
        if report["source_sha256"] != self.source_hash:
            self.symptom_status.setText("源报文已变化，请重新打开报文后再核对。")
            return
        self.symptom_vehicle.setVisible(report["needs_vehicle"] or self.symptom_vehicle.currentData() is not None)
        rows = []

        def add_samples(label, evidence):
            for data in evidence:
                sample = symptoms.Evidence(**data)
                name = symptoms.SPECS[sample.key][0]
                rows.append((label, name, symptoms.EXPECTED[sample.key], sample.meaning, sample.frame))
                self.symptom_evidence.append(sample)

        headline = symptoms.STATUS[report["status"]]
        finding = next((attempt["stage"] for attempt in report["attempts"] if attempt["status"] == "SUPPORTED"), None)
        if finding:
            headline += f" · {finding}"
        messages = [headline, *report["blockers"]]
        for index, attempt in enumerate(report["attempts"], 1):
            elapsed = (attempt["end_ns"] - attempt["start_ns"]) / 1e9
            summary = f"通道 {attempt['channel']} · {attempt['start_ns'] / 1e9:.3f} s 起 · {elapsed:.3f} s"
            rows.append((index, attempt["stage"], symptoms.STATUS[attempt["status"]], summary, ""))
            self.symptom_evidence.append(None)
            add_samples(index, attempt["evidence"])
        if not rows:
            add_samples("观察", report["observed"])
        self.set_rows(self.symptom_table, SYMPTOM_HEADERS, rows)
        try:
            if self.report_target is None:
                raise OSError("原分析目录不可用")
            target = self.report_target.with_name(f"symptom-{report['symptom']}.json")
            report["field_note"] = self.source_note
            atomic_write(target, json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
            messages.append(f"结果已保存 · {target}")
        except OSError as error:
            messages.append(f"反查报告保存失败 · {error}")
        self.symptom_status.setText("\n".join(messages))

    def jump_to_symptom_frame(self, index):
        evidence = self.symptom_evidence[index.row()]
        if evidence is None:
            return
        rows = list(self.frame_table.model().rows)
        row = next((i for i, item in enumerate(rows) if item[0] == evidence.frame), None)
        if row is None:
            row = len(rows)
            rows.append((evidence.frame, f"{evidence.time_ns / 1e9:.6f}", evidence.channel,
                         f"0x{evidence.can_id:X}", evidence.direction, evidence.data_hex))
            self.set_rows(self.frame_table, FRAME_HEADERS, rows)
            self.tabs.setTabText(1, "原始报文（含证据帧）")
        self.tabs.setCurrentWidget(self.frame_table)
        self.frame_table.selectRow(row)
        self.frame_table.scrollTo(self.frame_table.model().index(row, 0))

    def scan(self):
        if self.worker is not None:
            return
        self.status.setText("正在识别 CAN 盒…")
        self.start_job(FileInspectionJob(None, lambda *_args, **_options: devices(), {}, self), self.show_devices)

    @Slot(object)
    def show_devices(self, result):
        items, errors = result
        current = self.device.currentData()
        self.device.clear()
        for item in items:
            if isinstance(item, pcan_capture.Channel):
                port = f"USB{item.handle - 0x50}" if 0x51 <= item.handle <= 0x60 else f"0x{item.handle:02X}"
                label = f'{item.name} · {port}' + (" · 占用" if not item.available else "")
            else:
                label = item.label
            self.device.addItem(label, item)
        if not items:
            self.device.addItem("未识别到 CAN 盒")
        match = self.device.findData(current) if current is not None else -1
        first_available = next((i for i, item in enumerate(items) if getattr(item, "available", True)), 0)
        self.device.setCurrentIndex(match if match >= 0 else first_available)
        self.device.setToolTip("\n".join(errors))
        self.status.setText(f"已识别 {len(items)} 个设备或通道" if items else
                            "请检查 CAN 盒连接和厂商驱动，再点击「刷新设备」。")

    def show_folder(self):
        path = str(self.folder) if self.folder else "采集或分析前选择保存位置"
        self.path_label.setText(f"保存位置 · {path}")

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择报文和报告保存位置", str(self.folder or Path.home()))
        if not folder:
            return False
        self.folder = Path(folder)
        if self.settings is not None:
            self.settings.setValue("save_dir", folder)
        self.show_folder()
        return True

    def toggle_capture(self):
        if isinstance(self.worker, Receiver):
            self.stopping = True
            self.worker.requestInterruption()
            self.status.setText("正在停止并保存报文…")
            self.refresh_controls()
            return
        if self.worker is not None or (self.folder is None and not self.choose_folder()):
            return
        text = self.capture_symptom.currentText()
        matches = symptoms.match_symptoms(text)
        note = {"text": text, "rule": matches[0] if len(matches) == 1 else None} if text.strip() else None
        self.clear_results("正在只听采集")
        job = Receiver(self.folder, self.device.currentData(), self.bitrate.currentData(), self.channel.value() - 1,
                       self, symptom=note)
        job.progress.connect(self.show_progress)
        self.start_job(job, self.captured)

    def open_log(self):
        log, _ = QFileDialog.getOpenFileName(self, "选择要分析的报文", "", "CAN 报文 (*.blf *.asc)")
        if log and (self.folder is not None or self.choose_folder()):
            self.analyze(Path(log))

    def clear_results(self, title):
        self.source_log = self.source_hash = self.source_note = self.auto_symptom = self.pending_symptom = None
        self.symptom_evidence = []
        self.result_title.setText(title)
        self.status.clear()
        self.set_rows(self.fault_table, FAULT_HEADERS, [])
        self.set_rows(self.frame_table, FRAME_HEADERS, [])
        self.tabs.setTabText(1, "原始报文")
        with QSignalBlocker(self.symptom_choice), QSignalBlocker(self.symptom_vehicle):
            self.symptom_choice.setCurrentIndex(0)
            self.symptom_vehicle.setCurrentIndex(0)
        self.symptom_vehicle.hide()
        self.symptom_original.hide()
        self.symptom_status.setText("采集或打开报文后可以核对现象。")
        self.set_rows(self.symptom_table, SYMPTOM_HEADERS, [])
        self.tabs.setCurrentWidget(self.fault_table)

    def analyze(self, log, *, target=None, auto_symptom=False):
        self.clear_results("正在分析报文")
        self.source_log = log
        self.auto_symptom = auto_symptom
        self.status.setText(log.name)
        self.report_target = target
        self.start_job(FileInspectionJob(log, inspect_log, {}, self), self.show_report)

    def start_job(self, job, ready, *, failed=None):
        self.worker = job
        job.result_ready.connect(ready)
        job.failed.connect(self.failed if failed is None else failed)
        job.finished.connect(self.finished)
        self.refresh_controls()
        job.start()

    @Slot(object)
    def show_progress(self, stats):
        if not self.stopping:
            self.status.setText(f'已采集 {stats["recorded"]:,} 帧')

    @Slot(object)
    def captured(self, result):
        self.capture_result = result
        if result.summary["driver_error"]:
            self.status.setText(f'采集被驱动中断 · {result.summary["driver_error"]}')
        elif result.log is None:
            self.status.setText("未收到报文。请核对接线、波特率和总线是否有数据。")
        if result.log is None:
            self.result_title.setText("采集已结束")
            if self.worker.symptom:
                self.symptom_original.setText(f"现场记录 · {self.worker.symptom['text']}")
                self.symptom_original.show()
                note = result.report.with_name("symptom_input.json")
                self.symptom_status.setText(f"证据不足 · 未收到报文\n现场记录已保存 · {note}")
                self.tabs.setCurrentWidget(self.symptom_page)

    @Slot(object)
    def show_report(self, result):
        if self.close_pending:
            return
        report, groups, frames, notes = result
        self.source_hash = report["source_sha256"]
        self.source_note = symptoms.read_note(self.source_log, self.source_hash)
        self.symptom_status.setText("选择一个现象，核对当前报文。")
        if self.source_note:
            self.symptom_original.setText(f"现场记录 · {self.source_note['text']}")
            self.symptom_original.show()
            if self.auto_symptom:
                self.pending_symptom = self.source_note["rule"]
                if self.pending_symptom is None:
                    self.symptom_status.setText("已保存现场原文。可选择一项已支持的现象核对。")
                    self.tabs.setCurrentWidget(self.symptom_page)
        self.auto_symptom = False
        current, dbc, historic = groups
        observed = report["reports"]["DM1"]["stats"]["dm1_messages"] or report["dbc_faults"]["matched_frames"]
        if current or dbc:
            title = "识别到故障信息"
        elif historic:
            title = "识别到历史报码"
        else:
            title = "本段未识别到故障" if observed else "本段没有可判定的故障信息"
        self.result_title.setText(title)
        self.set_rows(self.fault_table, FAULT_HEADERS, current + dbc + historic)
        self.set_rows(self.frame_table, FRAME_HEADERS, frames)
        count = report["stats"]["scanned_frames"]
        self.tabs.setTabText(1, f"原始报文（前 {len(frames):,} 帧）" if len(frames) < count else "原始报文")
        lines = [f'{report["source"]} · {count:,} 帧 · 当前 {len(current)} 组 · DBC {len(dbc)} 组 · 历史 {len(historic)} 组']
        if report["stats"].get("capture_quality", {}).get("state") == "INCOMPLETE":
            lines.append("采集被中断，结果仅覆盖已保存的报文。")
        try:
            target = self.report_target or Path(mkdtemp(prefix="CraneDiag-分析-", dir=self.folder)) / "faults.json"
            self.report_target = target
            atomic_write(target, json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
            lines.append(f"结果已保存 · {target}")
        except OSError as exc:
            lines.append(f"结果保存失败 · {exc}")
        self.status.setText("\n".join(lines + notes))

    @Slot(str)
    def failed(self, message):
        self.result_title.setText("操作失败")
        self.status.setText(message)

    @Slot()
    def finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.stopping = False
        recording, self.capture_result = self.capture_result, None
        if self.close_pending:
            self.close()
        elif recording is not None:
            with QSignalBlocker(self.capture_symptom):
                self.capture_symptom.setCurrentIndex(-1)
                self.capture_symptom.clearEditText()
            self.symptom_hint.hide()
            if recording.log is not None:
                self.analyze(recording.log, target=recording.log.with_name("faults.json"), auto_symptom=True)
            else:
                self.refresh_controls()
        elif self.pending_symptom:
            rule, self.pending_symptom = self.pending_symptom, None
            self.tabs.setCurrentWidget(self.symptom_page)
            self.symptom_choice.setCurrentIndex(self.symptom_choice.findData(rule))
        else:
            self.refresh_controls()

    def closeEvent(self, event):
        if self.worker is not None:
            self.close_pending = True
            self.worker.requestInterruption()
            event.ignore()
        else:
            super().closeEvent(event)


def launch_service(app: QApplication, smoke_report):
    window = ServiceWindow(QSettings("CraneDiag", "CraneDiag-service"))
    app.setWindowIcon(window.windowIcon())
    window.show()
    if smoke_report is not None:
        smoke_report.mkdir(parents=True, exist_ok=True)
        target = smoke_report / "report.json"
        window.analyze(resource_root() / "examples/traces/abnormal.blf", target=target)
        window.worker.finished.connect(lambda: app.exit(0 if target.is_file() else 3))
    return app.exec()
