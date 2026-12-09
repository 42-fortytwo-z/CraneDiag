"""Desktop browser for the selected vehicle's fault workbook."""

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QSize, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSplitter, QTabBar, QTableView, QVBoxLayout,
)

from .vehicles import VEHICLE_LABELS


class VehicleDialog(QDialog):
    def __init__(self, vehicle, store, parent=None, *, snapshot=None):
        super().__init__(parent)
        self.vehicle, self.store = vehicle, store
        self.catalog = None
        self.setObjectName("VehicleCatalog")
        title = "报码匹配" if snapshot is not None else "车型资料"
        self.setWindowTitle(f"{VEHICLE_LABELS[vehicle]} · {title}")
        self.resize(QSize(820, 660).boundedTo(self.screen().availableSize() - QSize(24, 56)))
        layout = QVBoxLayout(self)
        label = QLabel(VEHICLE_LABELS[vehicle], objectName="Subhead")
        top = QHBoxLayout()
        top.addWidget(label, 1)
        if snapshot is None:
            import_button = QPushButton("导入 / 更新故障码表")
            import_button.clicked.connect(self.import_workbook)
            top.addWidget(import_button)
        layout.addLayout(top)

        self.source = QLabel(textFormat=Qt.TextFormat.PlainText, wordWrap=True)
        self.source.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.source)

        self.tabs = QTabBar(objectName="VehicleTabs")
        self.tabs.addTab("故障码")
        self.tabs.addTab("规则依据")
        self.tabs.setExpanding(False)
        layout.addWidget(self.tabs)
        filters = QHBoxLayout()
        self.controller = QComboBox(accessibleName="故障来源工作表")
        filters.addWidget(self.controller)
        self.search = QLineEdit(placeholderText="搜索 SPN、FMI、故障码或关键词", accessibleName="搜索车型资料")
        self.search.setClearButtonEnabled(True)
        filters.addWidget(self.search, 1)
        layout.addLayout(filters)

        self.table = QTableView(accessibleName="车型故障条目")
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.model = QStandardItemModel(self.table)
        self.table.setModel(self.model)
        self.detail = QPlainTextEdit(readOnly=True, accessibleName="工作表原文")
        self.detail.setPlaceholderText("选择条目查看工作表原文")
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.table)
        splitter.addWidget(self.detail)
        splitter.setSizes([270, 200])
        layout.addWidget(splitter, 1)

        self.notice = QLabel(textFormat=Qt.TextFormat.PlainText, wordWrap=True)
        layout.addWidget(self.notice)
        self.table.selectionModel().currentChanged.connect(self.show_detail)
        self.tabs.currentChanged.connect(self.render)
        self.controller.currentIndexChanged.connect(self.render)
        self.search.textChanged.connect(self.render)
        if snapshot is not None:
            self.set_catalog(snapshot)
        else:
            try:
                self.set_catalog(self.store.load(self.vehicle))
            except (OSError, ValueError) as exc:
                self.set_catalog(None)
                self.notice.setText(f"读取车型资料失败 · {exc}")

    def import_workbook(self):
        name, _ = QFileDialog.getOpenFileName(
            self, f"导入 {VEHICLE_LABELS[self.vehicle]} 故障码表", "", "Excel (*.xlsx)",
        )
        if not name:
            return
        try:
            catalog = self.store.import_workbook(self.vehicle, Path(name))
        except (OSError, ValueError) as exc:
            self.notice.setText(f"导入失败，已保留现有资料 · {exc}")
        else:
            self.set_catalog(catalog)

    def set_catalog(self, catalog):
        self.catalog = catalog
        with QSignalBlocker(self.controller):
            self.controller.clear()
            self.controller.addItem("全部工作表")
            if catalog is not None:
                for name in dict.fromkeys(fault.sheet for fault in catalog.faults):
                    self.controller.addItem(name, name)
        if catalog is None:
            self.source.setText("此车型暂无故障码表，可导入对应的 XLSX。")
            self.source.setToolTip("")
        else:
            count = sum(fault.has_code for fault in catalog.faults)
            self.source.setText(f"{catalog.source} · {count:,} 条有码记录")
            self.source.setToolTip(f"SHA-256  {catalog.sha256}")
        self.render()

    def render(self):
        rules = self.tabs.currentIndex() == 1
        sheet = self.controller.currentData()
        query = self.search.text().casefold().split()
        self.model.clear()
        self.model.setHorizontalHeaderLabels(("来源行", "SPN", "FMI", "故障码 / 标识", "故障描述"))
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.detail.clear()
        for fault in self.catalog.faults if self.catalog else ():
            if (sheet and fault.sheet != sheet) or (rules and not fault.has_criteria):
                continue
            values = (f"{fault.sheet}!{fault.row}", fault.spn, fault.fmi, " / ".join(fault.codes),
                      fault.description)
            search = " ".join((*values, fault.ecu, fault.enable, fault.trigger, fault.duration,
                               fault.recovery, fault.recovery_duration, fault.action)).casefold()
            if all(part in search for part in query):
                items = [QStandardItem(value.replace("\n", " ")) for value in values]
                items[0].setData(fault, Qt.ItemDataRole.UserRole)
                self.model.appendRow(items)
        if self.model.rowCount():
            self.table.setCurrentIndex(self.model.index(0, 0))
        note = "表中条件待核验，仅供查阅。离线回放使用独立的规则配置。" if rules else ""
        self.notice.setText(f"{self.model.rowCount():,} 条记录  {note}".rstrip())

    def show_detail(self, index, _previous):
        fault = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        if fault is None:
            self.detail.clear()
            return
        lines = [f"{fault.sheet}!{fault.row}   {fault.ecu}", fault.description or "（源表未填写故障描述）"]
        if fault.spn or fault.fmi:
            lines.append(f"SPN  {fault.spn or '—'}    FMI  {fault.fmi or '—'}")
        lines.append(f"故障码 / 标识  {' / '.join(fault.codes) or ('—' if fault.spn else '源表未填写')}")
        duration = "（表头 ms）" if fault.sheet in ("Sheet1", "VCU", "BMS") else ""
        trigger = "故障原因分析" if fault.sheet == "TCU" else "触发／判定条件"
        action = "恢复策略" if fault.sheet in ("Sheet1", "VCU") else "处置策略"
        fields = (
            ("检测使能／前置条件", fault.enable), (trigger, fault.trigger),
            (f"判断持续时间{duration}", fault.duration),
            ("恢复／取消条件", fault.recovery), (f"恢复持续时间{duration}", fault.recovery_duration),
            (action, fault.action),
        )
        lines.extend(f"{label}\n{value}" for label, value in fields if value)
        self.detail.setPlainText("\n\n".join(lines))
