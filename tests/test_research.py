"""Offline engineering workflow, deterministic mock CAN interfaces and reporting."""
import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog  # noqa: E402
from test_desktop import await_job  # noqa: E402
from test_dm1 import SINGLE, write_log  # noqa: E402

from cranediag import capture, pcan_capture, research, tsmaster_capture  # noqa: E402
from cranediag.rd_desktop import ResearchWindow  # noqa: E402
from cranediag.recordings import RecordingOptions  # noqa: E402


@pytest.fixture
def ui(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    app = QApplication.instance() or QApplication([])
    window = ResearchWindow(QSettings(str(tmp_path/"rd.ini"), QSettings.Format.IniFormat))
    window.show()
    app.processEvents()
    try:
        yield app, window
    finally:
        await_job(app, window)
        window.close()


def test_help_document_contrast_after_theme_changes(ui):
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QTabWidget
    from cranediag.rd_style import colors as palette

    def luminance(color):
        rgb = color.getRgbF()[:3]
        return sum(w * (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055)**2.4)
                   for c, w in zip(rgb, (0.2126, 0.7152, 0.0722)))

    app, window = ui
    for mode in ("dark", "light", "dark"):
        window.set_theme(mode)
        dialog = window.help_dialog()
        dialog.show()
        try:
            tabs = dialog.findChild(QTabWidget)
            assert tabs.count() == 2
            for i in range(tabs.count()):
                tabs.setCurrentIndex(i)
                app.processEvents()
                doc = tabs.currentWidget()
                assert doc.toPlainText().strip()
                doc.selectAll()
                p = doc.viewport().palette()
                assert p.color(QPalette.Base).name() == palette(mode)["panel"]
                for fg, bg in ((QPalette.Text, QPalette.Base),
                               (QPalette.HighlightedText, QPalette.Highlight)):
                    low, high = sorted(luminance(p.color(role)) for role in (fg, bg))
                    assert (high + 0.05) / (low + 0.05) >= 4.5
        finally:
            dialog.close()
            dialog.deleteLater()


def test_fault_view_filter_export_and_clear(ui, tmp_path, monkeypatch):
    app, window = ui
    path = tmp_path / "日志.blf"
    write_log(path, [(0, 0, SINGLE), (100, 0, SINGLE)])
    lab = window.lab
    assert window.tabs.currentWidget() is lab
    assert not hasattr(window, "switch_mode")
    lab.analyze(path)
    assert not window.vehicle_choice.isEnabled()
    await_job(app, window)
    assert lab.selected.kind == "当前报码" and lab.selected.count == 2
    lab.search.setText("不存在的类型")
    assert lab.selected is None
    lab.search.setText("74565")
    assert lab.selected.frame == 1
    lab.frame.click()
    await_job(app, window)
    assert lab.raw.isVisible()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    lab.export.click()
    saved, = tmp_path.rglob("faults.json")
    data = json.loads(saved.read_text(encoding="utf-8"))
    assert data["engineering"]["events"][0]["frame"] == 1
    window.vehicle_choice.setCurrentIndex(window.vehicle_choice.findData("26"))
    assert lab.result is None and not lab.raw.isVisible() and not lab.export.isEnabled()


def test_cancel_analysis_leaves_no_stale_result(ui, tmp_path, monkeypatch):
    import time
    from cranediag.domain.frames import ReplayCancelled

    app, window = ui

    def deferred(path, *, cancelled, **_):
        stop_at = time.monotonic() + 2
        while time.monotonic() < stop_at:
            if cancelled():
                raise ReplayCancelled()
            time.sleep(.01)
        raise AssertionError("did not receive cancel")

    monkeypatch.setattr(research, "analyze", deferred)
    window.lab.analyze(tmp_path/"dummy.asc")
    window.lab.cancel.click()
    await_job(app, window)
    assert "取消" in window.status.text()
    assert not window.lab.export.isEnabled() and not window.lab.events
    assert window.vehicle_choice.isEnabled()


@pytest.mark.parametrize("backend", ("tsmaster", "pcan"))
def test_hardware_dispatch_and_automatic_analysis(ui, tmp_path, monkeypatch, backend):
    app, window = ui
    ts = tsmaster_capture.Device(3, 0, b"demo", b"0000")
    pc = pcan_capture.Channel(81, "sim", True)
    monkeypatch.setattr(pcan_capture, "channels", lambda: [pc] if backend == "pcan" else [])
    monkeypatch.setattr(tsmaster_capture, "devices", lambda: [ts] if backend == "tsmaster" else [])
    received = {}

    def mock_record(folder, device, bitrate, **kwargs):
        received.update(device=device, bitrate=bitrate, **kwargs)
        path = Path(folder)/"capture.blf"
        write_log(path, [(0, 0, SINGLE)])
        return capture.CaptureResult(path, path.with_suffix(".json"),
            dict(backend=backend, state="STOPPED", driver_error=None, channels={"0": 1}, recorded=1,
                 device="fake", hardware_channel="1", bitrate=bitrate))
    monkeypatch.setattr(pcan_capture, "record", mock_record)
    monkeypatch.setattr(tsmaster_capture, "record", mock_record)
    window.go("capture")
    window.log_folder = tmp_path
    window.recording = RecordingOptions("both", "示例", True, 10)
    window.physical.setValue(3)
    window.pcan_scan.click()
    await_job(app, window)
    assert window.pcan_start.isEnabled()
    window.pcan_start.click()
    await_job(app, window)
    assert received["recording"].split == 10 and received["recording"].format == "both"
    if backend == "tsmaster":
        assert received["device"] == ts and received["channel"] == 2
    else:
        assert received["device"] == 81 and received["duration"] is None
    assert window.tabs.currentWidget() is window.lab
    assert window.lab.result and (tmp_path/"faults.json").is_file()
    assert window.can_replay_capture()


def test_public_demo_shows_timestamps_and_raw_frame(ui):
    app, window = ui
    lab = window.lab
    lab.demo.click()
    await_job(app, window)
    assert not lab.crane.image.isNull()
    assert [e.kind for e in lab.events] == ["当前报码", "历史报码"]
    assert lab.clock.text() == "16:08:38.100"
    assert lab.match.text() == "16:08:38.400"
    lab.table.activated.emit(lab.table.currentIndex())
    await_job(app, window)
    assert "18FECA9A" in lab.raw.text()
    window.go("dm1")
    assert not window.import_scroll.isVisible()
