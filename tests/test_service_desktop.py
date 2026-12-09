import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QFileDialog  # noqa: E402
from test_desktop import await_job  # noqa: E402
from test_dm1 import SINGLE, write_log  # noqa: E402


def test_service_symptom_lists_show_selectable_cases_under_disabled_headings(monkeypatch):
    from cranediag import service_desktop, symptoms

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(service_desktop.ServiceWindow, "scan", lambda self: None)
    window = service_desktop.ServiceWindow()
    try:
        app.processEvents()
        expected = [key for _, keys in symptoms.GROUPS for key in keys]
        assert len(expected) == len(set(expected)) == len(symptoms.SYMPTOMS)
        assert expected[:7] == ["ready", "shift", "no_drive", "rex", "slow_charge", "air_compressor", "pto"]
        for combo in (window.capture_symptom, window.symptom_choice):
            actual = [combo.itemData(i) for i in range(combo.count()) if combo.itemData(i) is not None]
            assert actual == expected
            for heading, _ in symptoms.GROUPS:
                row = combo.findText(heading)
                assert row >= 0 and not combo.model().item(row).isEnabled()
    finally:
        window.close()


def test_service_theme_switches_colours_and_remembers_preference(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtGui import QPalette

    from cranediag.service_desktop import ServiceWindow

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ServiceWindow, "scan", lambda self: None)
    settings_path = str(tmp_path / "service.ini")
    settings = QSettings(settings_path, QSettings.Format.IniFormat)
    window = ServiceWindow(settings)
    try:
        app.processEvents()
        assert window.theme_name == "light"
        original = window.open_button.icon().pixmap(17, 17).toImage()
        window.theme_button.click()
        assert window.theme_name == "dark"
        assert window.theme_button.text() == "切换日间"
        assert window.fault_table.palette().color(QPalette.ColorRole.Base).name() == "#142334"
        assert window.open_button.icon().pixmap(17, 17).toImage() != original
    finally:
        window.close()

    window = ServiceWindow(QSettings(settings_path, QSettings.Format.IniFormat))
    try:
        assert window.theme_name == "dark"
        window.theme_button.click()
        assert window.theme_name == "light"
        assert settings.value("theme") == "light"
    finally:
        window.close()


def test_service_opens_log_and_saves_faults_in_chosen_folder(tmp_path, monkeypatch):
    from cranediag import service_desktop

    app = QApplication.instance() or QApplication([])
    log = tmp_path / "现场.blf"
    write_log(log, [(0, 0, SINGLE)])
    saved = tmp_path / "保存目录"
    saved.mkdir()
    monkeypatch.setattr(service_desktop, "devices", lambda: ([], []))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(log), ""))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(saved))
    window = service_desktop.ServiceWindow()
    try:
        assert not hasattr(window, "vehicle_catalog")
        window.folder_button.click()
        window.open_button.click()
        await_job(app, window)
        assert window.result_title.text() == "识别到故障信息"
        assert window.fault_table.model().rows[0][1] == "SPN 74565 / FMI 7"
        assert window.frame_table.model().rowCount() == 1
        report, = saved.rglob("faults.json")
        assert json.loads(report.read_text(encoding="utf-8"))["stats"]["scanned_frames"] == 1
        assert log.exists()
    finally:
        window.close()


def test_service_can_select_symptom_after_opening_and_jump_beyond_preview(tmp_path, monkeypatch):
    from dataclasses import asdict

    from cranediag import service_desktop, symptoms
    from cranediag.profile import sha

    app = QApplication.instance() or QApplication([])
    log = tmp_path / "现场.blf"
    write_log(log, [(i * 10, 0, SINGLE) for i in range(501)])
    evidence = symptoms.Evidence("ready", 0, 5_000_000_000, 501, 0, SINGLE[0], SINGLE[1], "RX", 300_000_000)
    monkeypatch.setattr(service_desktop, "devices", lambda: ([], []))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(log), ""))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    monkeypatch.setattr(symptoms, "inspect", lambda p, **_: {
        "source_sha256": sha(p), "symptom": "ready", "status": "INSUFFICIENT", "needs_vehicle": False,
        "blockers": [], "attempts": [], "observed": [asdict(evidence)],
    })
    window = service_desktop.ServiceWindow()
    try:
        window.open_button.click()
        await_job(app, window)
        window.tabs.setCurrentWidget(window.symptom_page)
        window.symptom_choice.setCurrentIndex(window.symptom_choice.findData("ready"))
        await_job(app, window)
        assert window.symptom_status.text().startswith("证据不足")
        window.symptom_table.doubleClicked.emit(window.symptom_table.model().index(0, 0))
        assert window.tabs.currentWidget() == window.frame_table
        assert window.frame_table.model().rows[500][0] == 501
        summary, = tmp_path.rglob("symptom-ready.json")
        assert json.loads(summary.read_text(encoding="utf-8"))["observed"][0]["frame"] == 501
    finally:
        window.close()


def test_service_manual_capture_stops_and_automatically_analyzes(tmp_path, monkeypatch):
    from time import monotonic

    from PySide6.QtTest import QTest
    from test_pcan_capture import Driver

    from cranediag import pcan_capture, service_desktop

    class FaultDriver(Driver):
        def Read(self, channel):
            status, frame, stamp = super().Read(channel)
            frame.ID, frame.DATA = SINGLE[0], bytes.fromhex(SINGLE[1])
            frame.LEN = len(frame.DATA)
            return status, frame, stamp

    app = QApplication.instance() or QApplication([])
    driver = FaultDriver(1)
    monkeypatch.setattr(pcan_capture, "PCANBasic", lambda: driver)
    monkeypatch.setattr(service_desktop, "devices", lambda: (pcan_capture.channels(), []))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    window = service_desktop.ServiceWindow()
    try:
        app.processEvents()
        await_job(app, window)
        window.capture_symptom.setEditText("上不了高压")
        window.capture_button.click()
        assert window.capture_button.text() == "停止采集"
        assert not window.capture_symptom.isEnabled()
        deadline = monotonic() + 3
        while "read" not in driver.calls and monotonic() < deadline:
            QTest.qWait(10)
        assert "read" in driver.calls
        window.capture_button.click()
        await_job(app, window)
        assert window.capture_button.text() == "开始采集"
        assert window.result_title.text() == "识别到故障信息"
        assert driver.calls[-1] == "close"
        assert len(list(tmp_path.rglob("pcan.blf"))) == 1
        assert len(list(tmp_path.rglob("faults.json"))) == 1
        assert window.tabs.currentWidget() == window.symptom_page
        assert not window.capture_symptom.currentText()
        note, = tmp_path.rglob("symptom_input.json")
        report, = tmp_path.rglob("symptom-ready.json")
        assert json.loads(note.read_text(encoding="utf-8")) == {"text": "上不了高压", "rule": "ready"}
        assert json.loads(report.read_text(encoding="utf-8"))["field_note"]["text"] == "上不了高压"
        log, = tmp_path.rglob("pcan.blf")
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(log), ""))
        window.open_button.click()
        await_job(app, window)
        assert "上不了高压" in window.symptom_original.text()
        assert window.symptom_choice.currentData() is None
    finally:
        window.close()
