"""Compact settings for service users. Edits are committed only on Save."""
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QVBoxLayout,
)

from .adapters.timestamps import CHINA
from .recordings import FORMATS, INTERVALS, RecordingOptions


def format_label(key):
    return {"blf": "BLF", "asc": "ASC", "both": "BLF + ASC"}[key]


class RecordingDialog(QDialog):
    def __init__(self, parent, folder, options, backend):
        super().__init__(parent)
        self.setObjectName("VehicleCatalog")
        self.setWindowTitle("报文保存设置")
        self.setMinimumWidth(506)
        self.backend = backend
        self.now = datetime.now(CHINA)
        self.folder = folder
        self.options = options
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)
        layout.addWidget(QLabel("报文保存设置", objectName="Subhead"))
        form = QFormLayout()
        form.setVerticalSpacing(12)
        form.setHorizontalSpacing(16)
        directory = QHBoxLayout()
        self.location = QLineEdit(str(folder or ""), readOnly=True, placeholderText="首次采集时选择目录")
        self.location.setToolTip(self.location.text())
        pick = QPushButton("选择目录")
        pick.clicked.connect(self.choose)
        directory.addWidget(self.location, 1)
        directory.addWidget(pick)
        form.addRow("保存位置", directory)
        self.kind = QComboBox()
        for key, title in (("blf", "BLF   ·   文件较小"), ("asc", "ASC   ·   文本格式"),
                           ("both", "BLF + ASC   ·   同时保存")):
            self.kind.addItem(title, key)
        self.kind.setCurrentIndex(self.kind.findData(options.format))
        form.addRow("文件格式", self.kind)
        self.prefix = QLineEdit(options.prefix, placeholderText="可选，如车号或工单号")
        self.prefix.setMaxLength(48)
        form.addRow("文件名前缀", self.prefix)
        self.dated = QCheckBox("文件名附加采集日期和时间")
        self.dated.setChecked(options.dated)
        form.addRow("", self.dated)
        self.split = QComboBox()
        for mins in INTERVALS:
            self.split.addItem(f"每 {mins} 分钟另存一段" if mins else "不分段", mins)
        self.split.setCurrentIndex(self.split.findData(options.split))
        form.addRow("分段副本", self.split)
        layout.addLayout(form)
        area = QFrame(objectName="Metric")
        info = QVBoxLayout(area)
        info.setContentsMargins(13, 12, 13, 12)
        self.preview = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.note = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        for item in (self.preview, self.note):
            item.setMinimumHeight(item.fontMetrics().lineSpacing() * 3 + 10)
        self.note.setProperty("muted", True)
        info.addWidget(self.preview)
        info.addWidget(self.note)
        layout.addWidget(area)
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        self.save = QPushButton("保存设置")
        self.save.setDefault(True)
        self.save.setProperty("primary", True)
        self.save.clicked.connect(self.apply)
        row.addWidget(cancel)
        row.addWidget(self.save)
        layout.addLayout(row)
        self.kind.currentIndexChanged.connect(self.refresh)
        self.dated.toggled.connect(self.refresh)
        self.split.currentIndexChanged.connect(self.refresh)
        self.prefix.textChanged.connect(self.refresh)
        self.refresh()

    def choose(self):
        name = QFileDialog.getExistingDirectory(self, "选择保存位置", str(self.folder or Path.home()))
        if name:
            self.folder = Path(name)
            self.location.setText(name)
            self.location.setToolTip(name)
            self.refresh()

    def refresh(self, *_):
        options = RecordingOptions(self.kind.currentData(), self.prefix.text().strip(),
                                   self.dated.isChecked(), self.split.currentData())
        try:
            options.validate()
            if self.folder is not None and not self.folder.is_dir():
                raise ValueError("保存目录已不可用，请重新选择")
        except ValueError as error:
            self.save.setEnabled(False)
            self.preview.setText(str(error))
            self.note.setText("")
            return
        self.options = options
        self.save.setEnabled(True)
        stem = options.stem(self.backend, self.now)
        names = [f"{stem}.{ext}" for ext in FORMATS[options.format]]
        self.preview.setToolTip("\n".join(names))
        short = [self.preview.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, 421) for name in names]
        self.preview.setText("示例文件\n" + "\n".join(short))
        message = "每次采集使用独立目录。停止采集后自动保存报文和诊断报告。"
        if options.split:
            message += " 分段副本放在“分段报文”目录，同时保留整段文件用于分析，约需双倍空间。"
        self.note.setText(message)

    def apply(self):
        self.refresh()
        if self.save.isEnabled():
            self.accept()
