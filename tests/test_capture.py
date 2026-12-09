import json
from pathlib import Path
from time import sleep

import can
import pytest

from cranediag.capture import record_demo
from cranediag.profile import load
from cranediag.replay import replay
from test_cli import call

ROOT = Path(__file__).resolve().parents[1]


def packet(message):
    return (message.channel, message.arbitration_id, message.is_extended_id, message.is_fd,
            message.dlc, bytes(message.data), round(message.timestamp * 1000))


def test_capture_preserves_frames_and_replays_same_result(tmp_path):
    result = record_demo(tmp_path / "中文采集")
    assert result.log.name == "virtual.blf"
    assert result.report.parent == result.log.parent
    assert json.loads(result.report.read_text(encoding="utf-8")) == result.summary
    assert result.summary["simulation"] is True
    assert (result.summary["state"], result.summary["received"], result.summary["recorded"]) == ("COMPLETE", 41, 41)
    assert result.summary["channels"] == {"0": 28, "1": 13}
    assert result.summary["driver_dropped"] is None
    with can.BLFReader(result.log) as stored, can.BLFReader(ROOT / "examples/traces/abnormal.blf") as original:
        assert [packet(m) for m in stored] == [packet(m) for m in original]
    data = replay(result.log, load(ROOT / "profiles/demo"), None)
    assert (data["finding"]["state"], data["finding"]["cause_state"]) == ("TRIGGERED", "SUPPORTED")
    assert {e["bus"] for e in data["finding"]["evidence"]} == {"drive", "range"}


def test_operator_stop_preserves_partial_recording_and_existing_capture(tmp_path):
    observed = []
    results = [
        record_demo(tmp_path, progress=lambda stats: observed.append(stats["recorded"]),
                    cancelled=lambda: bool(observed)),
        record_demo(tmp_path, cancelled=lambda: True),
    ]
    stopped, empty = results
    assert stopped.summary["state"] == empty.summary["state"] == "STOPPED"
    assert 0 < stopped.summary["recorded"] < 41
    assert stopped.log.name == "partial.blf"
    with can.BLFReader(stopped.log) as reader:
        assert sum(1 for _ in reader) == stopped.summary["recorded"]
    assert empty.log is None
    assert stopped.report != empty.report


def test_queue_overflow_is_distinguished_from_driver_drops(tmp_path, monkeypatch):
    original = can.BLFWriter.on_message_received

    def slow_write(self, message):
        sleep(.14)
        original(self, message)

    monkeypatch.setattr(can.BLFWriter, "on_message_received", slow_write)
    result = record_demo(tmp_path, buffer_size=1)
    stats = result.summary
    assert stats["state"] == "INCOMPLETE"
    assert stats["queue_dropped"] > 0
    assert stats["driver_dropped"] is None
    assert stats["recorded"] + stats["queue_dropped"] == stats["received"]
    assert result.log.name == "partial.blf"
    report = replay(result.log, load(ROOT / "profiles/demo"), None)
    assert report["finding"]["state"] == "UNKNOWN"
    assert report["finding"]["reason"] == "CAPTURE_INCOMPLETE"
    assert report["stats"]["capture_quality"]["queue_dropped"] == stats["queue_dropped"]


def test_write_failure_records_status_and_does_not_publish_log(tmp_path, monkeypatch):
    def fail_write(self, message):
        raise OSError("simulated writer failure")

    monkeypatch.setattr(can.BLFWriter, "on_message_received", fail_write)
    with pytest.raises(OSError, match="simulated writer failure"):
        record_demo(tmp_path)
    assert not list(tmp_path.rglob("*.blf"))
    evidence, = tmp_path.rglob("capture.json")
    assert json.loads(evidence.read_text(encoding="utf-8"))["state"] == "FAILED"


def test_cli_lists_virtual_input_and_writes_replayable_blf(tmp_path):
    discovery = call("capture", "list")
    assert discovery.returncode == 0, discovery.stderr
    assert [d["backend"] for d in json.loads(discovery.stdout)] == ["virtual"]
    result = call("capture", "demo", "--out", tmp_path, "--case", "normal")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["state"] == "COMPLETE"
    reports = tmp_path / "报告"
    replayed = call("diagnose", "--profile", ROOT / "profiles/demo", "--log", data["log"], "--out", reports)
    assert replayed.returncode == 0, replayed.stderr
    report = json.loads((reports / "report.json").read_text(encoding="utf-8"))
    assert report["finding"]["state"] == "NOT_TRIGGERED"

