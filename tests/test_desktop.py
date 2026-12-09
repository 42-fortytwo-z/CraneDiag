import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QScrollArea  # noqa: E402

from cranediag.desktop import MainWindow, ProfileRun, chart_series  # noqa: E402
from cranediag.replay import ReplayCancelled  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])

def await_job(app, w):
    end = time.monotonic() + 10
    while w.worker is not None and time.monotonic() < end:
        app.processEvents()
        QTest.qWait(10)
    assert w.worker is None
    app.processEvents()


def test_vehicle_settings_and_results_are_isolated(app, tmp_path):
    from PySide6.QtCore import QSettings

    settings = QSettings(str(tmp_path / "desktop.ini"), QSettings.Format.IniFormat)
    demo = ROOT / "profiles/demo"
    w = MainWindow(demo, settings=settings)
    try:
        assert w.vehicle_choice.currentText() == "26 款 50T 增程"
        w.cfg_path.setText(str(tmp_path / "26-rules"))
        w.version.setText("sample26")
        w.open_demo()
        assert not w.vehicle_choice.isEnabled()
        await_job(app, w)
        assert w.save_button.isEnabled()
        assert w.cfg_path.text() == str(tmp_path / "26-rules")
        assert w.version.text() == "sample26"
        w.vehicle_choice.setCurrentIndex(w.vehicle_choice.findData("27"))
        assert w.result is None and not w.save_button.isEnabled() and not w.log_path.text()
        assert w.evidence.model().rowCount() == 0
        assert w.cfg_path.text() == str(demo) and not w.version.text()
        w.cfg_path.setText(str(tmp_path / "27-rules"))
        w.version.setText("sample27")
        w.vehicle_choice.setCurrentIndex(w.vehicle_choice.findData("26"))
        assert w.cfg_path.text() == str(tmp_path / "26-rules")
        assert w.version.text() == "sample26"
        w.vehicle_choice.setCurrentIndex(w.vehicle_choice.findData("27"))
    finally:
        w.close()
    reopened = MainWindow(demo, settings=QSettings(settings.fileName(), QSettings.Format.IniFormat))
    try:
        assert reopened.vehicle_choice.currentData() == "27"
        assert reopened.cfg_path.text() == str(tmp_path / "27-rules")
        assert reopened.version.text() == "sample27"
    finally:
        reopened.close()


def test_vehicle_replay_uses_only_its_saved_rule_directory(app, tmp_path):
    import shutil

    demo = ROOT / "profiles/demo"
    w = MainWindow(demo)
    try:
        for key, request_value in (("26", 1), ("27", 2)):
            w.vehicle_choice.setCurrentIndex(w.vehicle_choice.findData(key))
            local_profile = tmp_path / key
            shutil.copytree(demo, local_profile)
            rule = local_profile / "rules/rex.yaml"
            rule.write_text(rule.read_text(encoding="utf-8").replace(
                "signal: request, op: eq, value: 1", f"signal: request, op: eq, value: {request_value}",
            ), encoding="utf-8")
            w.cfg_path.setText(str(local_profile))
        for key, expected in (("26", "TRIGGERED"), ("27", "NOT_TRIGGERED"), ("26", "TRIGGERED")):
            w.vehicle_choice.setCurrentIndex(w.vehicle_choice.findData(key))
            w.log_path.setText(str(ROOT / "examples/traces/abnormal.blf"))
            w.start()
            await_job(app, w)
            assert w.cfg_path.text() == str(tmp_path / key)
            assert w.result.report["finding"]["state"] == expected
    finally:
        w.close()


def test_service_catalog_picks_current_vehicle_and_filters_rules(app, tmp_path, monkeypatch):
    import sys

    from PySide6.QtWidgets import QFileDialog
    from test_vehicles import vehicle_book

    from cranediag.editions import SERVICE
    from cranediag.vehicle_dialog import VehicleDialog
    from cranediag.vehicles import VehicleStore

    store = VehicleStore(tmp_path / "catalogs")
    older = vehicle_book(tmp_path / "26.xlsx", "26", "26 样例")
    newer = vehicle_book(tmp_path / "27.xlsx", "27", "27 样例", bms=True)
    store.import_workbook("26", older)
    store.import_workbook("27", newer)
    w = MainWindow(ROOT / "profiles/demo", edition=SERVICE, vehicle_store=store)
    views = []
    callback_errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: callback_errors.append(exc))

    def open_view(dialog):
        views.append(dialog)
        dialog.show()
        app.processEvents()

    monkeypatch.setattr(VehicleDialog, "exec", open_view)
    # The test owns the dialogs after opening them, so normal event processing retains them.
    monkeypatch.setattr(VehicleDialog, "deleteLater", lambda _: None)
    try:
        w.vehicle_catalog.click()
        assert "26 样例" in views[0].detail.toPlainText()
        w.vehicle_choice.setCurrentIndex(w.vehicle_choice.findData("27"))
        w.vehicle_catalog.click()
        view = views[1]
        assert "27 样例" in view.detail.toPlainText()
        view.tabs.setCurrentIndex(1)
        view.controller.setCurrentIndex(view.controller.findData("BMS"))
        view.search.setText("006")
        assert view.model.rowCount() == 1
        assert "样例条件" in view.detail.toPlainText()
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(older), ""))
        view.import_workbook()
        assert "已保留现有资料" in view.notice.text()
        assert view.model.rowCount() == 1
        assert store.load("27").source == newer.name
        assert not callback_errors
    finally:
        for dialog in views:
            dialog.close()
        w.close()

def test_import_actions_remain_reachable_in_a_short_window(app):
    w = MainWindow(ROOT / "profiles/demo")
    w.resize(1240, 510)
    w.show()
    app.processEvents()
    try:
        scroll = w.findChild(QScrollArea)
        assert w.height() == 510
        assert scroll.verticalScrollBar().maximum() > 0
        scroll.ensureWidgetVisible(w.demo_button)
        assert scroll.viewport().rect().contains(
            w.demo_button.mapTo(scroll.viewport(), w.demo_button.rect().center())
        )
        QTest.keyClick(w.demo_button, Qt.Key.Key_Space)
        await_job(app, w)
        assert w.result.report["finding"]["state"] == "TRIGGERED"
        assert w.state_label.property("tone") == "triggered"
        assert w.state_label.text() == "现象成立"
    finally:
        w.close()


def test_engineering_records_then_replays_virtual_demo(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    destination = tmp_path / "中文虚拟采集"
    destination.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(destination))
    w = MainWindow(ROOT / "profiles/demo")
    w.show()
    try:
        w.go("capture")
        QTest.keyClick(w.capture_button, Qt.Key.Key_Space)
        assert w.worker is not None
        assert not w.run_button.isEnabled()
        QTest.keyClick(w.capture_stop, Qt.Key.Key_Space)
        await_job(app, w)
        assert w.capture_result.summary["state"] == "STOPPED"
        assert not w.capture_replay.isEnabled()
        QTest.keyClick(w.capture_button, Qt.Key.Key_Space)
        await_job(app, w)
        assert w.capture_result.summary["recorded"] == 41
        assert w.capture_replay.isEnabled()
        QTest.keyClick(w.capture_replay, Qt.Key.Key_Space)
        await_job(app, w)
        assert w.result.report["finding"]["state"] == "TRIGGERED"
    finally:
        w.close()


def test_engineering_automatically_identifies_faults_after_stopping_pcan(app, tmp_path, monkeypatch):
    import json

    from PySide6.QtWidgets import QFileDialog
    from test_dm1 import SINGLE
    from test_pcan_capture import Driver

    from cranediag import pcan_capture

    class FaultDriver(Driver):
        def Read(self, channel):
            status, frame, stamp = super().Read(channel)
            frame.ID = SINGLE[0]
            frame.DATA = bytes.fromhex(SINGLE[1])
            frame.LEN = len(frame.DATA)
            return status, frame, stamp

    driver = FaultDriver(1)
    monkeypatch.setattr(pcan_capture, "PCANBasic", lambda: driver)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    w = MainWindow(ROOT / "profiles/demo")
    try:
        w.go("capture")
        w.pcan_scan.click()
        assert not hasattr(w, "pcan_duration")
        assert not w.pcan_stop.isEnabled()
        w.pcan_start.click()
        assert w.pcan_stop.isEnabled()
        assert not w.pcan_start.isEnabled()
        deadline = time.monotonic() + 4
        while "read" not in driver.calls and time.monotonic() < deadline:
            QTest.qWait(10)
        assert "read" in driver.calls
        w.pcan_stop.click()
        await_job(app, w)
        result = w.capture_result
        assert result.summary["duration_s"] is None
        assert result.summary["state"] == "COMPLETE"
        assert result.log.name == "pcan.blf"
        assert not w.pcan_stop.isEnabled()
        assert driver.calls[-1] == "close"
        assert w.capture_replay.isEnabled()
        assert w.protocol_mode.currentData() == "AUTO"
        assert w.protocol_report["protocol"] == "J1939_AUTO"
        assert not w.fault_result_card.isHidden()
        assert w.fault_result_badge.text() == "识别到故障信息"
        assert "SPN 74565 / FMI 7" in w.fault_result_evidence.text()
        assert w.protocol_report["stats"]["scanned_frames"] == result.summary["recorded"]
        assert w.protocol_report["stats"]["capture_quality"]["state"] == "COMPLETE"
        saved = json.loads(result.log.with_name("faults.json").read_text(encoding="utf-8"))
        assert saved["source_sha256"] == result.summary["log_sha256"]
        assert saved["reports"]["DM1"]["catalog_lookup"]["vehicle"] == "26"
    finally:
        w.close()


def test_engineering_inspects_dm1_and_exports_evidence(app, tmp_path, monkeypatch):
    import json
    from PySide6.QtWidgets import QFileDialog
    from test_dm1 import SINGLE, write_log

    source = tmp_path / "中文报码.blf"
    write_log(source, [(0, 0, SINGLE)])
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(source), "CAN"))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    w = MainWindow(ROOT / "profiles/demo")
    w.show()
    try:
        w.go("dm1")
        QTest.keyClick(w.protocol_pick, Qt.Key.Key_Space)
        await_job(app, w)
        rows = w.protocol_table.model().rows
        assert rows[0][:2] == (0x12345, 7)
        assert rows[0][-2] == 4
        assert w.protocol_save.isEnabled()
        QTest.keyClick(w.protocol_save, Qt.Key.Key_Space)
        report, = tmp_path.rglob("dm1.json")
        result = json.loads(report.read_text(encoding="utf-8"))
        assert result["messages"][0]["frame_sequences"] == [1]
    finally:
        w.close()


def test_auto_fault_lookup_matches_each_kind_to_the_selected_catalog(app, tmp_path, monkeypatch):
    import json

    from PySide6.QtWidgets import QFileDialog
    from test_dbc_faults import DBC
    from test_dm1 import write_log
    from test_vehicles import vehicle_book

    from cranediag.vehicles import VehicleStore

    source = tmp_path / "自动识别.blf"
    payload = "44 FF 0B F0 E9 04 FF FF"
    write_log(source, [(0, 0, (0x18FECA9A, payload)), (10, 1, (0x18FECB9A, payload)),
                       (20, 0, (0x100, "01 00 00 00 00 00 00 00"))])
    store = VehicleStore(tmp_path / "catalogs")
    store.import_workbook("26", vehicle_book(tmp_path / "26.xlsx", "26", "车型匹配样例"))
    dbc = tmp_path / "test.dbc"
    dbc.write_text(DBC.replace("256", str(0x80000100)), encoding="utf-8")
    store.set_dbc_files("26", [dbc])
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(source), ""))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    w = MainWindow(ROOT / "profiles/demo", vehicle_store=store)
    try:
        w.go("dm1")
        w.protocol_mode.setCurrentIndex(w.protocol_mode.findData("AUTO"))
        w.protocol_pick.click()
        await_job(app, w)
        assert not w.fault_result_card.isHidden()
        assert w.fault_result_badge.text() == "识别到故障信息"
        assert w.fault_result_title.text() == "车型匹配样例"
        assert "首帧 1" in w.fault_result_evidence.text()
        rows = w.protocol_table.model().rows
        assert [row[:4] for row in rows] == [
            ("车型匹配样例", "当前报码", 1, 520203),
            ("Drive_FaultLevel · 一级故障", "DBC 故障信号", 1, "—"),
            ("车型匹配样例", "历史报码", 1, 520203),
        ]
        assert w.protocol_lookup_button.isEnabled()
        w.protocol_table.selectRow(1)
        assert w.fault_result_title.text() == "Drive_FaultLevel · 一级故障"
        assert "0x100" in w.fault_result_evidence.text()
        assert "首帧 3" in w.fault_result_evidence.text()
        assert not w.protocol_lookup_button.isEnabled()
        w.protocol_save.click()
        saved, = tmp_path.rglob("faults.json")
        exported = json.loads(saved.read_text(encoding="utf-8"))
        assert exported["dbc_faults"]["groups"][0]["first"]["frame_sequences"] == [3]
        for kind, frame in (("DM1", 1), ("DM2", 2)):
            section = exported["reports"][kind]
            assert section["messages"][0]["frame_sequences"] == [frame]
            assert section["catalog_lookup"]["matches"][0]["spn"] == 520203
        w.protocol_mode.setCurrentIndex(w.protocol_mode.findData("DM1"))
        assert w.fault_result_card.isHidden()
    finally:
        w.close()


def test_j1939_lookup_keeps_vehicle_and_log_evidence_together(app, tmp_path, monkeypatch):
    import json

    from PySide6.QtWidgets import QFileDialog
    from test_dm1 import write_log
    from test_vehicles import vehicle_book

    from cranediag.vehicle_dialog import VehicleDialog
    from cranediag.vehicles import VehicleStore

    source = tmp_path / "车型报码.blf"
    coded = "44 FF 0B F0 E9 04 FF FF"
    write_log(source, [
        (0, 0, (0x18FECA9A, coded)),
        (10, 0, (0x18FECA9A, "44 FF 0B F0 E7 04 FF FF")),
        (20, 0, (0x18FECA9A, "44 FF 0B F0 E9 84 FF FF")),
        (30, 1, (0x18FECB9A, coded)),
    ])
    store = VehicleStore(tmp_path / "catalogs")
    original = store.import_workbook("26", vehicle_book(tmp_path / "26.xlsx", "26", "26 款匹配条目"))
    store.import_workbook("27", vehicle_book(tmp_path / "27.xlsx", "27", "27 款匹配条目"))
    w = MainWindow(ROOT / "profiles/demo", vehicle_store=store)
    views = []
    monkeypatch.setattr(VehicleDialog, "exec", lambda dialog: views.append((
        dialog.windowTitle(), dialog.model.rowCount(), dialog.detail.toPlainText(),
    )))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(source), ""))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    try:
        w.go("dm1")
        w.protocol_pick.click()
        await_job(app, w)
        rows = w.protocol_table.model().rows
        assert [row[2] for row in rows] == ["26 款匹配条目", "表中无匹配", "旧转换方式"]
        w.protocol_table.selectRow(1)
        assert not w.protocol_lookup_button.isEnabled()
        w.protocol_table.selectRow(0)
        assert w.protocol_lookup_button.isEnabled()
        store.import_workbook("26", vehicle_book(tmp_path / "26-new.xlsx", "26", "更新后的资料"))
        w.protocol_lookup_button.click()
        assert views[-1][1] == 1 and "26 款匹配条目" in views[-1][2]
        assert "通讯中断" in views[-1][2]
        w.protocol_save.click()
        report, = tmp_path.rglob("dm1.json")
        data = json.loads(report.read_text(encoding="utf-8"))
        assert data["messages"][0]["frame_sequences"] == [1]
        lookup = data["catalog_lookup"]
        assert (lookup["vehicle"], lookup["workbook"], lookup["sha256"]) == (
            "26", original.source, original.sha256,
        )
        match, = lookup["matches"]
        assert (match["spn"], match["fmi"]) == (520203, 9)
        assert match["candidates"][0]["row"] == 4
        w.vehicle_choice.setCurrentIndex(w.vehicle_choice.findData("27"))
        assert w.protocol_report is None and not w.protocol_lookup_button.isEnabled()
        w.go("dm1")
        w.protocol_mode.setCurrentIndex(w.protocol_mode.findData("DM2"))
        w.protocol_pick.click()
        await_job(app, w)
        assert w.protocol_table.model().rows[0][2] == "27 款匹配条目"
    finally:
        w.close()


def test_j1939_summary_lookup_includes_a_code_after_preview(app, tmp_path, monkeypatch):
    import json
    from functools import partial

    from PySide6.QtWidgets import QFileDialog
    from test_dm1 import SINGLE, write_log
    from test_vehicles import vehicle_book

    from cranediag import dm1
    from cranediag.desktop import PROTOCOL_READERS
    from cranediag.vehicles import VehicleStore

    source = tmp_path / "尾段报码.blf"
    late = 0x18FECA9A, "44 FF 0B F0 E9 04 FF FF"
    write_log(source, [(0, 0, SINGLE), (10, 1, late), (20, 1, late)])
    store = VehicleStore(tmp_path / "catalogs")
    store.import_workbook("26", vehicle_book(tmp_path / "26.xlsx", "26", "尾段命中"))
    monkeypatch.setitem(PROTOCOL_READERS, "DM1", partial(dm1.inspect_dm1, limit=1))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(source), ""))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    w = MainWindow(ROOT / "profiles/demo", vehicle_store=store)
    try:
        w.go("dm1")
        w.protocol_pick.click()
        await_job(app, w)
        assert w.protocol_table.model().rowCount() == 1
        w.protocol_grouped.setChecked(True)
        assert w.protocol_table.model().rowCount() == 2
        assert w.protocol_table.model().rows[0][:4] == (520203, 9, "尾段命中", 2)
        assert w.protocol_lookup_button.isEnabled()
        w.protocol_grouped.setChecked(False)
        assert w.protocol_table.model().rowCount() == 1
        w.protocol_save.click()
        report, = tmp_path.rglob("dm1.json")
        data = json.loads(report.read_text(encoding="utf-8"))
        assert len(data["messages"]) == 1
        match, = data["catalog_lookup"]["matches"]
        assert (match["spn"], match["fmi"]) == (520203, 9)
        group = data["dtc_summary"]["groups"][0]
        assert group["last"]["frame_sequences"] == [3]
    finally:
        w.close()


def test_engineering_inspects_uds_and_switches_protocol(app, tmp_path, monkeypatch):
    import json
    from PySide6.QtWidgets import QFileDialog
    from test_uds import REQ, RES, log_uds

    source = tmp_path / "中文UDS.blf"
    log_uds(source, [(0, 0, REQ, "03 22 F1 90"), (20, 0, RES, "04 62 F1 90 2A")])
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(source), "CAN"))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    w = MainWindow(ROOT / "profiles/demo")
    w.show()
    try:
        w.go("dm1")
        w.protocol_mode.setCurrentIndex(w.protocol_mode.findData("UDS"))
        assert w.uds_request_id.isVisible() and w.uds_response_id.isVisible()
        w.uds_request_id.setText(hex(REQ))
        w.uds_response_id.setText(hex(RES))
        QTest.keyClick(w.protocol_pick, Qt.Key.Key_Space)
        await_job(app, w)
        assert "F190" in w.protocol_table.model().rows[-1][5]
        QTest.keyClick(w.protocol_save, Qt.Key.Key_Space)
        report, = tmp_path.rglob("uds.json")
        result = json.loads(report.read_text(encoding="utf-8"))
        assert result["messages"][-1]["details"] == {"did": 0xF190, "data_hex": "2a"}
        w.protocol_mode.setCurrentIndex(w.protocol_mode.findData("DM2"))
        assert not w.uds_request_id.isVisible()
        assert not w.protocol_save.isEnabled() and not w.protocol_table.model().rows
    finally:
        w.close()


def test_engineering_runs_and_exports_timing_demo(app, tmp_path, monkeypatch):
    import json
    from PySide6.QtWidgets import QFileDialog

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    w = MainWindow(ROOT / "profiles/demo")
    w.show()
    try:
        w.go("frames")
        w.frame_workspace.setCurrentWidget(w.timing_page)
        QTest.keyClick(w.timing_demo, Qt.Key.Key_Space)
        await_job(app, w)
        assert w.timing_table.model().rowCount() == 3
        assert "DEMO" in w.timing_summary.text()
        assert w.timing_save.isEnabled()
        QTest.keyClick(w.timing_save, Qt.Key.Key_Space)
        report, = tmp_path.rglob("timing.json")
        data = json.loads(report.read_text(encoding="utf-8"))
        assert data["policy"]["demo"] is True
        assert {row["state"] for row in data["results"]} == {"WITHIN_LIMIT", "GAP_EXCEEDED", "UNKNOWN"}
        assert not w.traffic_save.isEnabled()
    finally:
        w.close()


def test_engineering_switches_multi_rule_results_and_evidence(app, tmp_path):
    import json

    w = MainWindow(ROOT / "profiles/demo")
    w.show()
    try:
        QTest.keyClick(w.multi_demo_button, Qt.Key.Key_Space)
        await_job(app, w)
        assert w.finding_choice.count() == 2
        assert w.evidence.model().rowCount() > 0
        w.finding_choice.setCurrentIndex(1)
        assert w.state_label.text() == "本段未触发"
        assert w.evidence.model().rowCount() == 0
        w.finding_choice.setCurrentIndex(0)
        w.go("evidence")
        w.evidence.selectRow(0)
        w.locate_evidence()
        assert w.frames.currentIndex().isValid()
        result = w.export_to(tmp_path / "多规则报告")
        assert len(json.loads(result.with_suffix(".json").read_text(encoding="utf-8"))["findings"]) == 2
    finally:
        w.close()


def test_engineering_timing_browse_and_run_use_the_selected_files(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QPushButton
    from test_timing import check, make_policy, timing_log

    source = tmp_path / "中文核验.asc"
    timing_log(source)
    policy = make_policy(tmp_path / "中文配置.json", [check("超限观察", can_id="0x101")])
    selected = iter((policy, source))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(next(selected)), ""))
    w = MainWindow(ROOT / "profiles/demo")
    w.show()
    try:
        w.go("frames")
        w.frame_workspace.setCurrentWidget(w.timing_page)
        buttons = {button.accessibleName(): button for button in w.timing_inputs.findChildren(QPushButton)}
        for name in ("选择核验配置", "选择CAN 日志"):
            QTest.keyClick(buttons[name], Qt.Key.Key_Space)
        assert (w.timing_policy.text(), w.timing_log.text()) == (str(policy), str(source))
        QTest.keyClick(w.timing_run, Qt.Key.Key_Space)
        await_job(app, w)
        assert w.timing_table.model().rows[0][3:7] == ("间隔超限", "200.000 / 150", 2, "2 → 7")
    finally:
        w.close()


def test_engineering_scans_full_traffic_without_profile_and_exports(app, tmp_path, monkeypatch):
    import json
    from PySide6.QtWidgets import QFileDialog
    from test_traffic import make_traffic

    log = tmp_path / "交通样例.blf"
    make_traffic(log)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(log), "CAN"))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    w = MainWindow(tmp_path / "missing-profile")
    w.show()
    try:
        w.go("frames")
        w.frame_workspace.setCurrentWidget(w.traffic_page)
        QTest.keyClick(w.traffic_pick, Qt.Key.Key_Space)
        await_job(app, w)
        assert w.traffic_table.model().rowCount() == 5
        assert w.frames.model().rowCount() == 0
        w.traffic_channel.setCurrentIndex(w.traffic_channel.findData(1))
        assert w.traffic_table.model().rowCount() == 1
        QTest.keyClick(w.traffic_save, Qt.Key.Key_Space)
        report, = tmp_path.rglob("traffic.json")
        saved = json.loads(report.read_text(encoding="utf-8"))
        assert saved["stats"]["scanned_frames"] == 10
        assert len(saved["streams"]) == 5
    finally:
        w.close()


@pytest.mark.parametrize("ext", ["blf", "asc"])
def test_desktop_workflow(app, tmp_path, ext):
    w = MainWindow(ROOT / "profiles/demo")
    w.show()
    w.log_path.setText(str(ROOT / "examples/traces" / f"abnormal.{ext}"))
    QTest.mouseClick(w.run_button, Qt.MouseButton.LeftButton)
    await_job(app, w)
    assert w.result.report["finding"]["state"] == "TRIGGERED"
    assert w.frames.model().rowCount() > 1
    w.tabs.setCurrentWidget(w.evidence)
    w.evidence.selectRow(0)
    w.locate_evidence()
    assert w.tabs.currentWidget() is w.frame_workspace
    assert w.frame_workspace.currentWidget() is w.frame_preview
    assert w.frames.currentIndex().isValid()
    assert w.signal_choice.count() >= 3
    report = w.export_to(tmp_path / "中文报告")
    assert report.exists() and (report.parent / "report.json").exists()
    w.close()

def test_error_clears_previous_report(app):
    w = MainWindow(ROOT / "profiles/demo")
    w.log_path.setText(str(ROOT / "examples/traces/abnormal.blf"))
    w.start()
    await_job(app, w)
    assert w.result is not None
    w.log_path.setText(str(ROOT / "does-not-exist.blf"))
    w.start()
    await_job(app, w)
    assert w.result is None
    assert not w.save_button.isEnabled()
    assert "失败" in w.status.text()
    w.close()

def test_preview_cap_preserves_report_and_cancellation():
    profile = ROOT / "profiles/demo"
    source = ROOT / "examples/traces/abnormal.blf"
    result = ProfileRun(cap=1).collect(profile, source, None, lambda: False)
    assert result.read > len(result.frames)
    assert result.report["finding"]["state"] == "TRIGGERED"
    assert result.evidence_frames
    with pytest.raises(ReplayCancelled):
        ProfileRun().collect(profile, source, None, lambda: True)

def test_signal_gaps_do_not_get_joined():
    x, y = chart_series([(0, 1.0), (100, 2.0), (1000, 3.0)], 200)
    assert x == [0, 100, 1000, 1000]
    assert y[2] != y[2]  # NaN intentionally breaks the line.

def test_close_cancels_background_job(app, monkeypatch):
    from cranediag import desktop
    import threading
    entered = threading.Event()
    stopped = threading.Event()

    def blocking(*args, cancelled, **kwargs):
        entered.set()
        until = time.monotonic() + 3
        while not cancelled() and time.monotonic() < until:
            time.sleep(.005)
        if cancelled():
            stopped.set()
            raise ReplayCancelled()
        raise AssertionError("Interruption not requested")

    monkeypatch.setattr(desktop, "replay", blocking)
    w = MainWindow(ROOT / "profiles/demo")
    w.show()
    w.log_path.setText(str(ROOT / "examples/traces/abnormal.blf"))
    w.start()
    assert entered.wait(1)
    assert not w.close()  # Reject close until worker has released the log.
    await_job(app, w)
    assert stopped.is_set()
    assert not w.isVisible() and w.result is None

def test_evidence_outside_preview_is_selectable(app):
    w = MainWindow(ROOT / "profiles/demo")
    result = ProfileRun(cap=1).collect(
        ROOT / "profiles/demo", ROOT / "examples/traces/abnormal.blf", None, lambda: False)
    w.present(result)
    w.go("frames")
    w.frame_id.setText("7FF")
    assert w.frames.model().rowCount() == 0
    assert "预览" in w.frame_summary.text()
    index = next(i for i, row in enumerate(w.evidence.model().rows) if row[0] > 1)
    w.evidence.selectRow(index)
    w.locate_evidence()
    assert len(w.frames.model().rows) == 2
    assert w.frames.currentIndex().row() == 1
    assert w.frame_id.text() == ""
    w.close()
