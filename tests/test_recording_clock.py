"""Synthetic offline checks for recording formats, clocks, and service evidence."""
from datetime import datetime

import can
import pytest

from cranediag.adapters.file import FileSource
from cranediag.adapters.timestamps import CHINA, date_ns, display_time
from cranediag.capture import record_hardware, read_capture_quality
from cranediag.profile import sha
from cranediag.recordings import RecordingOptions
from test_dm1 import SINGLE


def rows(path):
    source = FileSource(path)
    frames = list(source.frames())
    return [(frame.sequence, frame.t_ns, display_time(source.first_wall_ns, frame.t_ns)) for frame in frames]


def test_trigger_overrides_creation_time_and_handles_midnight(tmp_path):
    p = tmp_path / "day.asc"
    p.write_text("date Sun Dec 13 08:00:00 2026\nbase hex timestamps absolute\n"
                 "Begin Triggerblock Sat Dec 12 11:59:59.999 PM 2026\n"
                 "0.000000 1 18FECA9Ax Rx d 8 44 FF 45 23 27 04 FF FF\n"
                 "0.002000 1 18FECA9Ax Rx d 8 44 FF 45 23 27 04 FF FF\n")
    assert rows(p) == [(1, 0, "2026-12-12T23:59:59.999+08:00"),
                       (2, 2000000, "2026-12-13T00:00:00.001+08:00")]


def test_asc_without_internal_events_line_does_not_skip_first_frame(tmp_path):
    p = tmp_path / "field.asc"
    body = ("base hex timestamps absolute\n"
            "0.402000 2 18FECA9Ax Rx d 8 44 FF 45 23 27 04 FF FF\n"
            "1.204000 2 18FECA9Ax Rx d 8 44 FF 45 23 27 04 FF FF\n")
    p.write_text("date Sat Dec 05 04:08:38 PM 2026\n" + body)
    assert rows(p) == [(1, 0, "2026-12-05T16:08:38.402+08:00"),
                       (2, 802000000, "2026-12-05T16:08:39.204+08:00")]
    for header in ("", "date invalid\n", "date Thu Jan 01 00:00:00 1970\n"):
        p.write_text(header + body)
        assert rows(p) == [(1, 0, None), (2, 802000000, None)]
    assert date_ns("2026-12-05 08:08:38Z") == date_ns("Sat Dec 05 16:08:38 2026")


def test_relative_asc_and_multiple_trigger_blocks(tmp_path):
    p = tmp_path/"blocks.asc"
    p.write_text("base hex timestamps relative\ninternal events logged\n"
                 "Begin Triggerblock Sun Dec 13 08:00:00 2026\n"
                 "0.10 1 100 Rx d 1 00\n0.20 1 100 Rx d 1 01\nEnd TriggerBlock\n"
                 "Begin Triggerblock Sun Dec 13 08:00:05 2026\n0.00 1 100 Rx d 1 01\n")
    assert [v[1] for v in rows(p)] == [0, 200000000, 4900000000]


def stream(writer, stats):
    for delta in [0, 0.12, 60, 122]:
        writer.on_message_received(can.Message(timestamp=1700000000.007 + delta,
                                   channel=0, arbitration_id=SINGLE[0], is_extended_id=True,
                                   data=bytes.fromhex(SINGLE[1])))
        stats["recorded"] += 1
    return True


@pytest.mark.parametrize("backend,fmt", [("pcan", "both"), ("tsmaster", "asc"), ("pcan", "blf")])
def test_named_recording_with_parts_and_clock(tmp_path, backend, fmt):
    opts = RecordingOptions(fmt, "工单01", True, 1)
    result = record_hardware(tmp_path, backend, "test", "1", 500000, None, stream, recording=opts)
    directory = result.log.parent
    assert result.log.name.startswith("工单01_" + backend + "_")
    assert len(result.summary["files"]) == (2 if fmt == "both" else 1)
    assert not list(directory.rglob("*.part"))
    for info in result.summary["files"]:
        log = directory/info["name"]
        assert read_capture_quality(log, sha(log))["state"] == "COMPLETE"
        assert read_capture_quality(log, "different") is None
        data = rows(log)
        assert data[0][2] == "2023-11-15T06:13:20.007+08:00"
        assert data[-1][2] == "2023-11-15T06:15:22.007+08:00"
        parts = sorted((directory/"分段报文").glob("*" + log.suffix))
        assert len(parts) == 3
        assert [stamp for part in parts for _, _, stamp in rows(part)] == [stamp for _, _, stamp in data]


def test_settings_validation():
    opts = RecordingOptions("both", "A", True, 5)
    assert opts.stem("pcan", datetime(2026, 12, 5, 1, 2, 3, tzinfo=CHINA)) == "A_pcan_20261205_010203"
    for example in ("bad/name", "..", "bad:prefix", "bad\\name"):
        with pytest.raises(ValueError):
            RecordingOptions(prefix=example).validate()


def test_dm2_is_receipt_time_not_inferred_onset(tmp_path):
    from cranediag import research, service_faults as sf
    from cranediag.vehicles import VehicleStore
    path = tmp_path/"history.asc"
    path.write_text("date Sat Dec 05 04:08:38 PM 2026\nbase hex timestamps absolute\n"
                    "0.402000 1 18FECB9Ax Rx d 8 44 FF 45 23 27 04 FF FF\n")
    report, events = research.analyze(path, vehicle="26", store=VehicleStore(tmp_path/"store"),
                                      cancelled=lambda: False)
    group, = report["reports"]["DM2"]["dtc_summary"]["groups"]
    assert group["first_seen"] == group["last_seen"] == "2026-12-05T16:08:38.402+08:00"
    assert group["time_meaning"] == "historical_report_received"
    assert "历史报码收到时间" in sf.fault_clock(*sf.row_times(report)[0], historical=True)
    assert events[0].kind == "历史报码"
