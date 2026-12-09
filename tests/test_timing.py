from hashlib import sha256
import json

import can
import pytest

from test_cli import call


def timing_log(path, *, late_frame=False):
    rows = [(0, 0, 0x100), (0, 0, 0x101), (0, 1, 0x100),
            (100, 0, 0x100), (100, 1, 0x100), (200, 0, 0x100), (200, 0, 0x101),
            (300, 0, 0x100), (300, 0, 0x102), (400, 0, 0x100), (400, 0, 0x101)]
    if late_frame:
        rows.append((50, 0, 0x100))
    with can.Logger(path) as writer:
        for t, channel, identifier in rows:
            writer.on_message_received(can.Message(
                timestamp=1_700_000_000 + t / 1000, channel=channel, arbitration_id=identifier,
                is_extended_id=False, data=[0x01], check=True,
            ))


def check(name, channel=0, can_id="0x100", **overrides):
    return {"name": name, "channel": channel, "can_id": can_id, "extended": False, "fd": False,
            "direction": "RX", "period_ms": 100, "max_gap_ms": 150, **overrides}


def make_policy(path, checks, *, start=0, end=400):
    policy = {"schema_version": "1.0", "name": "合成周期核验", "source": "DEMO 合成窗口",
              "demo": True, "window_ms": {"start": start, "end": end}, "checks": checks}
    path.write_text(json.dumps(policy, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.mark.parametrize("suffix", (".asc", ".blf"))
def test_cli_checks_matching_intervals_and_preserves_evidence(tmp_path, suffix):
    log = tmp_path / f"周期样例{suffix}"
    timing_log(log)
    cfg = make_policy(tmp_path / "周期配置.json", [
        check("相等也通过", max_gap_ms=100), check("超限", can_id="0x101"),
        check("单帧", can_id="0x102"), check("未观察通道", channel=3),
        check("别的格式", extended=True), check("别的方向", direction="TX"),
        check("末端未覆盖", channel=1),
    ])
    run = call("inspect-timing", "--log", log, "--policy", cfg)
    assert run.returncode == 0, run.stderr
    data = json.loads(run.stdout)
    assert data["policy"]["source_sha256"] == sha256(cfg.read_bytes()).hexdigest()
    assert data["source_sha256"] == sha256(log.read_bytes()).hexdigest()
    results = data["results"]
    assert [(item["state"], item["reason"]) for item in results] == [
        ("WITHIN_LIMIT", "WITHIN_LIMIT"), ("GAP_EXCEEDED", "INTERVAL_OVER_LIMIT"),
        ("UNKNOWN", "ONLY_ONE_FRAME"), ("UNKNOWN", "CHANNEL_NOT_OBSERVED"),
        ("UNKNOWN", "MESSAGE_NOT_OBSERVED"), ("UNKNOWN", "MESSAGE_NOT_OBSERVED"),
        ("UNKNOWN", "WINDOW_EDGES_UNVERIFIED"),
    ]
    assert results[0]["over_limit_intervals"] == 0
    assert (results[1]["over_limit_intervals"], results[1]["max_interval_ns"],
            results[1]["max_interval_frames"]) == (2, 200_000_000, [2, 7])
    assert results[3]["channel_data_frames"] == 0


def test_window_bounds_and_truncated_capture_do_not_invent_intervals(tmp_path):
    from cranediag.timing import inspect_timing

    log = tmp_path / "window.blf"
    timing_log(log)
    cfg = tmp_path / "window.json"
    rule = check("窗口", can_id="0x101")
    row, = inspect_timing(log, make_policy(cfg, [rule], start=100, end=300))["results"]
    assert (row["frames"], row["max_interval_ns"], row["reason"]) == (1, None, "ONLY_ONE_FRAME")
    row, = inspect_timing(log, make_policy(cfg, [rule], end=401))["results"]
    assert (row["state"], row["reason"]) == ("UNKNOWN", "WINDOW_NOT_COVERED")
    assert row["max_interval_frames"] == [2, 7]


def test_equal_timestamps_alone_cannot_verify_a_period(tmp_path):
    from cranediag.timing import inspect_timing

    log = tmp_path / "same-clock.blf"
    with can.Logger(log) as writer:
        for timestamp, identifier in [(1, 0x100), (1, 0x100), (1.1, 0x101)]:
            writer.on_message_received(can.Message(
                timestamp=timestamp, channel=0, arbitration_id=identifier,
                is_extended_id=False, data=[0x11], check=True,
            ))
    cfg = make_policy(tmp_path / "same-clock.json", [check("同一时刻出现两帧")], end=100)
    row, = inspect_timing(log, cfg)["results"]
    assert (row["state"], row["reason"], row["same_timestamp_intervals"]) == (
        "UNKNOWN", "NO_DISTINCT_TIMESTAMPS", 1,
    )


@pytest.mark.parametrize("missing_recording", (True, False))
def test_capture_quality_overrides_interval_verdict(tmp_path, missing_recording):
    from cranediag.timing import inspect_timing

    log = tmp_path / ("partial.blf" if missing_recording else "bad-clock.blf")
    timing_log(log, late_frame=not missing_recording)
    if missing_recording:
        capture = {"simulation": True, "backend": "virtual", "log": log.name, "state": "INCOMPLETE",
                   "log_sha256": sha256(log.read_bytes()).hexdigest(), "received": 12, "recorded": 11,
                   "queue_dropped": 1, "receive_timeouts": 0}
        log.with_name("capture.json").write_text(json.dumps(capture), encoding="utf-8")
    cfg = make_policy(tmp_path / "quality.json", [check("可观测超限", can_id="0x101")])
    row, = inspect_timing(log, cfg)["results"]
    assert row["state"] == "UNKNOWN"
    assert row["reason"] == ("CAPTURE_INCOMPLETE" if missing_recording else "INVALID_TIMEBASE")
    assert row["over_limit_intervals"] == 2


def test_ambiguous_or_invalid_expectations_are_rejected(tmp_path):
    log = tmp_path / "source.blf"
    timing_log(log)
    cfg = tmp_path / "policy.json"
    for checks in ([check("周期小于门限", max_gap_ms=90)],
                   [check("重复 A"), check("重复 B", can_id=0x100)],
                   [check("标准帧越界", can_id="0x800")]):
        make_policy(cfg, checks)
        result = call("inspect-timing", "--log", log, "--policy", cfg)
        assert result.returncode == 2 and "invalid choice" not in result.stderr
        assert not result.stdout
