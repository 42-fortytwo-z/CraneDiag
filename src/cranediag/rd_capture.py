"""Hardware recording for the engineering desktop. Devices are scanned on demand."""
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QPushButton, QSpinBox

from . import pcan_capture, tsmaster_capture
from .desktop import CaptureJob
from .recording_dialog import RecordingDialog, format_label
from .recordings import RecordingOptions


@dataclass(frozen=True)
class Port:
    device: object
    available: bool = True


def enumerate_ports(_, *, cancelled):
    items, errors = [], []
    for name, devices in (("PCAN", pcan_capture.channels), ("TSMaster", tsmaster_capture.devices)):
        if cancelled():
            break
        try:
            for device in devices():
                if isinstance(device, pcan_capture.Channel):
                    state = "空闲" if device.available else "占用"
                    label = f"PCAN · {device.name} · 0x{device.handle:02X} · {state}"
                else:
                    label = device.label
                items.append((label, Port(device, getattr(device, "available", True))))
        except (OSError, RuntimeError, AttributeError) as exc:
            errors.append(f"{name} · {exc}")
    return items, errors


class RecordJob(CaptureJob):
    def __init__(self, parent, folder, device, bitrate, channel, options):
        super().__init__(folder, parent, pcan_config=(device, bitrate))
        self.channel, self.options = channel, options

    def run(self):
        device, rate = self.pcan_config
        options = dict(progress=self.progress.emit, cancelled=self.isInterruptionRequested, recording=self.options)
        try:
            if isinstance(device, pcan_capture.Channel):
                result = pcan_capture.record(self.folder, device.handle, rate, duration=None, **options)
            else:
                result = tsmaster_capture.record(self.folder, device, rate, channel=self.channel, **options)
        except Exception as error:
            self.failed.emit(str(error))
        else:
            self.result_ready.emit(result)


class LabCapture:
    def capture_page(self):
        page = super().capture_page()
        self.recording = RecordingOptions.load(self.settings)
        folder = self.settings.value("rd/save_dir", "", type=str) if self.settings is not None else ""
        self.log_folder = Path(folder) if folder and Path(folder).is_dir() else None
        self.pcan_scan.setText("识别 CAN 盒")
        self.pcan_channel.setAccessibleName("CAN 设备")
        self.pcan_channel.setItemText(0, "等待识别 CAN 盒")
        self.pcan_bitrate.setAccessibleName("采集波特率")
        self.pcan_status.setText("连接 CAN 盒后识别设备，请核对通道和波特率。")
        for label in page.findChildren(QLabel):
            if label.text().startswith("PCAN ·"):
                label.setText("PCAN / TSMaster · 经典 CAN 只听采集")
        self.physical = QSpinBox(accessibleName="物理通道")
        self.physical.setRange(1, 8)
        self.physical.setPrefix("通道 ")
        self.physical.hide()
        self.logging = QPushButton("报文保存设置")
        self.logging.clicked.connect(self.edit_recording)
        self.log_info = QLabel(wordWrap=True)
        self.log_info.setProperty("muted", True)
        options = QHBoxLayout()
        options.addWidget(self.physical)
        options.addWidget(self.log_info, 1)
        options.addWidget(self.logging)
        layout = page.layout()
        layout.insertLayout(layout.count()-2, options)
        self.describe_recording()
        return page

    def describe_recording(self):
        mins = self.recording.split
        split = f"每 {mins} 分钟另存一段" if mins else "不分段"
        folder = self.log_folder or "首次采集时选择目录"
        self.log_info.setText(f"{format_label(self.recording.format)}  ·  {split}  ·  {folder}")

    def edit_recording(self):
        port = self.pcan_channel.currentData()
        ts = port and isinstance(port.device, tsmaster_capture.Device)
        dialog = RecordingDialog(self, self.log_folder, self.recording, "tsmaster" if ts else "pcan")
        try:
            if dialog.exec():
                self.log_folder, self.recording = dialog.folder, dialog.options
                if self.settings is not None and self.log_folder:
                    self.settings.setValue("rd/save_dir", str(self.log_folder))
                self.recording.persist(self.settings)
                self.describe_recording()
        finally:
            dialog.deleteLater()

    def scan_pcan(self):
        if self.worker is None:
            self.status.setText("正在识别 CAN 设备…")
            self.start_inspection(Path("."), enumerate_ports, {}, self.show_ports,
                                  self.pcan_status.setText, lambda: self.status.setText("识别已取消"))

    def show_ports(self, result):
        items, errors = result
        with QSignalBlocker(self.pcan_channel):
            self.pcan_channel.clear()
            for name, port in items:
                self.pcan_channel.addItem(name, port)
            if not items:
                self.pcan_channel.addItem("未识别到 CAN 设备")
            self.pcan_channel.setCurrentIndex(next((i for i, p in enumerate(items) if p[1].available), 0))
        self.pcan_status.setToolTip("\n".join(errors))
        self.pcan_status.setText(f"识别到 {len(items)} 个设备或通道" if items else
                                 ("\n".join(errors) or "未发现可用设备，请检查驱动和接线。"))
        self.status.setText("设备识别完成")

    def start_pcan(self):
        port = self.pcan_channel.currentData()
        if self.worker or not port or not port.available:
            return
        if not self.log_folder or not self.log_folder.is_dir():
            path = QFileDialog.getExistingDirectory(self, "选择采集输出目录")
            if not path:
                return
            self.log_folder = Path(path)
            if self.settings is not None:
                self.settings.setValue("rd/save_dir", path)
            self.describe_recording()
        self.capture_result = None
        self.cancel_pending = False
        self.worker = RecordJob(self, self.log_folder, port.device, self.pcan_bitrate.currentData(),
                                self.physical.value()-1, self.recording)
        self.worker.progress.connect(self.capture_progress)
        self.worker.result_ready.connect(self.present_capture)
        self.worker.failed.connect(self.capture_failed)
        self.worker.finished.connect(self.completed)
        self.capture_counts.setText("总计 0 帧")
        self.capture_state.setText("只听采集中，正在等待报文…")
        self.status.setText("采集中，停止后自动分析当前车型的报文。")
        self.busy.show()
        self.refresh_buttons()
        self.worker.start()

    def present_capture(self, result):
        stats = result.summary
        if stats["backend"] not in ("pcan", "tsmaster"):
            return super().present_capture(result)
        self.capture_result = result
        self.capture_progress(stats)
        title = "采集结束" if stats["state"] != "INCOMPLETE" else "录制存在缺口"
        if stats.get("driver_error"):
            title += " · " + str(stats["driver_error"])
        self.capture_state.setText(f"{title} · {stats['device']} · 通道 {stats['hardware_channel']}\n"
                                   f"{result.log or result.report}")
        self.status.setText(title if stats["recorded"] else "只听采集未收到报文")

    def can_replay_capture(self):
        return super().can_replay_capture() or bool(
            self.worker is None and self.capture_result and self.capture_result.log
            and self.capture_result.summary["backend"] == "tsmaster")

    def replay_capture(self):
        if self.can_replay_capture() and self.capture_result.summary["backend"] == "tsmaster":
            self.identify_capture_faults(self.capture_result.log)
        else:
            super().replay_capture()

    def identify_capture_faults(self, log, *, save_report=False):
        self.lab.analyze(Path(log), save_report=save_report)

    def refresh_buttons(self):
        super().refresh_buttons()
        if hasattr(self, "logging"):
            port = self.pcan_channel.currentData()
            self.physical.setVisible(bool(port and isinstance(port.device, tsmaster_capture.Device)))
            self.physical.setEnabled(self.worker is None)
            self.logging.setEnabled(self.worker is None)
