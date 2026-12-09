import hashlib
import json
import os

import can
import pytest

from test_cli import call


def make_traffic(log):
    with can.Logger(log) as writer:
        for offset, channel, flags in (
            (0, 0, {}), (0, 1, {}), (0, 0, {"is_extended_id": True}),
            (0, 0, {"is_rx": False}), (0, 0, {"is_fd": True}),
            (10, 0, {}), (10, 0, {}), (12, 0, {"is_remote_frame": True}),
            (20, 0, {"is_error_frame": True}), (40, 0, {}),
        ):
            options = {"is_extended_id": False, "is_rx": True, **flags}
            empty = flags.get("is_remote_frame") or flags.get("is_error_frame")
            writer.on_message_received(can.Message(
                timestamp=1_700_000_000 + offset / 1000, channel=channel, arbitration_id=0x123,
                data=() if empty else (0x21,), **options, check=True,
            ))


@pytest.mark.parametrize("suffix", (".asc", ".blf"))
def test_report_counts_streams_and_preserves_largest_gap_evidence(tmp_path, suffix):
    path = tmp_path / f"中文报文{suffix}"
    make_traffic(path)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    completed = call("inspect-traffic", "--log", path)
    assert completed.returncode == 0, completed.stderr
    report = json.loads(completed.stdout)
    assert report["source_sha256"] == before == hashlib.sha256(path.read_bytes()).hexdigest()
    summary = report["stats"]
    assert (summary["scanned_frames"], summary["data_frames"], summary["error_frames"],
            summary["remote_frames"], summary["stream_count"]) == (10, 8, 1, 1, 5)
    group = next(row for row in report["streams"] if row["frames"] == 4)
    assert (group["channel"], group["can_id"], group["extended"], group["fd"], group["direction"]) == (
        0, 0x123, False, False, "RX",
    )
    assert group["intervals"] == 3
    assert group["min_interval_ns"] == 0
    assert group["mean_interval_ns"] == pytest.approx(40_000_000 / 3, abs=1000)
    assert group["max_interval_ns"] == pytest.approx(30_000_000, abs=1000)
    assert group["max_interval_frames"] == [7, 10]
    assert group["same_timestamp_intervals"] == 1
    single = [row for row in report["streams"] if row["frames"] == 1]
    assert all(row["max_interval_ns"] is None and row["max_interval_frames"] == [] for row in single)


def test_stream_limit_keeps_scanning_and_analysis_can_cancel(tmp_path, monkeypatch):
    from cranediag import traffic
    from cranediag.domain.frames import ReplayCancelled

    path = tmp_path / "traffic.blf"
    make_traffic(path)
    monkeypatch.setattr(traffic, "MAX_STREAMS", 1)
    report = traffic.inspect_traffic(path)
    assert report["stats"]["untracked_data_frames"] == 4
    assert report["stats"]["scanned_frames"] == 10
    assert report["streams"][0]["frames"] == 4
    with pytest.raises(ReplayCancelled):
        traffic.inspect_traffic(path, cancelled=lambda: True)


def test_does_not_export_statistics_if_log_changes_during_read(tmp_path):
    from cranediag.traffic import inspect_traffic

    path = tmp_path / "changing.blf"
    make_traffic(path)
    stamp = path.stat()
    checks = 0

    def touch_during_read():
        nonlocal checks
        checks += 1
        if checks == 2:
            os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2_000_000_000))
        return False

    with pytest.raises(ValueError, match="日志在扫描期间发生变化"):
        inspect_traffic(path, cancelled=touch_during_read)
