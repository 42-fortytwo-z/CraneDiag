import json

import can
import pytest

from test_cli import call

SINGLE = (0x18FECA9A, "44 FF 45 23 27 04 FF FF")
BAM = (0x18ECFF9A, "20 0A 00 02 FF CA FE 00")
DT1 = (0x18EBFF9A, "01 44 FF 45 23 27 04 56")
DT2 = (0x18EBFF9A, "02 34 43 02 FF FF FF FF")


def write_log(path, entries):
    with can.Logger(path) as writer:
        for time_ms, channel, (identifier, payload) in entries:
            writer.on_message_received(can.Message(
                timestamp=1_700_000_000 + time_ms / 1000, channel=channel, arbitration_id=identifier,
                is_extended_id=True, data=bytes.fromhex(payload), check=True,
            ))


@pytest.mark.parametrize("suffix", (".blf", ".asc"))
def test_cli_reads_dm1_without_dbc(tmp_path, suffix):
    path = tmp_path / f"中文样例{suffix}"
    write_log(path, [(0, 0, SINGLE)])
    result = call("inspect-dm1", "--log", path)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["stats"]["scanned_frames"] == 1
    message, = data["messages"]
    assert (message["channel"], message["source_address"], message["transport"]) == (0, 0x9A, "SINGLE")
    assert message["frame_sequences"] == [1]
    assert message["lamps"]["mil"] == {"status": 1, "flash": 3}
    assert message["dtcs"] == [
        {"spn": 0x12345, "fmi": 7, "occurrence": 4, "conversion_method": 0, "raw_hex": "45232704"},
    ]


def test_empty_and_legacy_dm1_are_not_decoded_as_standard_codes(tmp_path):
    from cranediag.dm1 import inspect_dm1

    path = tmp_path / "codes.blf"
    write_log(path, [
        (0, 0, (0x18FECA9A, "00 FF 00 00 00 00 FF FF")),
        (10, 0, (0x18FECA9A, "00 FF FF FF FF FF FF FF")),
        (20, 0, (0x18FECA9A, "44 FF 45 23 27 84 FF FF")),
    ])
    result = inspect_dm1(path)
    assert result["stats"]["dm1_messages"] == 3
    assert result["stats"]["empty_dm1"] == 1
    assert result["stats"]["unavailable_dm1"] == 1
    assert result["stats"]["decoded_dtcs"] == 0
    code, = result["messages"][1]["dtcs"]
    assert (code["spn"], code["fmi"], code["conversion_method"], code["raw_hex"]) == (None, None, 1, "45232784")


def test_bam_isolated_by_channel_and_source(tmp_path):
    from cranediag.dm1 import inspect_dm1

    path = tmp_path / "multi.blf"
    write_log(path, [
        (0, 0, BAM), (5, 1, BAM), (10, 0, (0x18ECFFB1, BAM[1])),
        (50, 0, DT1), (55, 1, DT1), (60, 0, (0x18EBFFB1, DT1[1])),
        (100, 0, DT2), (105, 1, DT2), (110, 0, (0x18EBFFB1, DT2[1])),
    ])
    result = inspect_dm1(path)
    assert result["stats"]["bam_completed"] == 3
    assert result["stats"]["decoded_dtcs"] == 6
    assert [(m["channel"], m["source_address"], m["frame_sequences"]) for m in result["messages"]] == [
        (0, 0x9A, [1, 4, 7]), (1, 0x9A, [2, 5, 8]), (0, 0xB1, [3, 6, 9]),
    ]
    assert [(d["spn"], d["fmi"]) for d in result["messages"][0]["dtcs"]] == [(0x12345, 7), (0x23456, 3)]
    group = result["dtc_summary"]["groups"][0]
    assert group["first"]["frame_sequences"] == [1, 4, 7]
    assert group["last"]["transport"] == "BAM"


@pytest.mark.parametrize(("entries", "issue"), [
    ([(0, 0, BAM), (50, 0, DT1), (100, 0, DT1), (150, 0, DT2)], "BAM_SEQUENCE"),
    ([(0, 0, BAM), (800, 0, DT1), (850, 0, DT2)], "BAM_TIMEOUT"),
    ([(0, 0, BAM), (50, 0, DT1)], "BAM_EOF"),
    ([(0, 0, BAM), (50, 0, DT2)], "BAM_SEQUENCE"),
    ([(0, 0, BAM), (50, 0, (0x18ECFF9A, "20 0A 00 02 FF CB FE 00")), (100, 0, DT2)], "BAM_REPLACED"),
    ([(0, 0, (0x18ECFF9A, "20 0A 00 03 FF CA FE 00")), (50, 0, DT1)], "BAM_HEADER"),
    ([(0, 0, (0x18EC129A, "10 0A 00 02 01 CA FE 00"))], "UNSUPPORTED_TRANSPORT"),
])
def test_incomplete_or_unsupported_transport_cannot_produce_codes(tmp_path, entries, issue):
    from cranediag.dm1 import inspect_dm1

    path = tmp_path / "bad.blf"
    write_log(path, entries)
    result = inspect_dm1(path)
    assert result["messages"] == []
    assert result["stats"]["issues"] == {issue: 1}
    assert result["issues"][0]["reason"] == issue
    assert result["issues"][0]["start_sequence"] == 1


def test_preview_limit_does_not_change_totals_or_stop_scan(tmp_path):
    from cranediag.dm1 import inspect_dm1

    path = tmp_path / "preview.blf"
    write_log(path, [(i * 10, 0, SINGLE) for i in range(5)])
    result = inspect_dm1(path, limit=2)
    assert result["stats"]["decoded_dtcs"] == 5
    assert result["stats"]["message_preview_omitted"] == 3
    assert len(result["messages"]) == 2


@pytest.mark.parametrize("family", ("dm1", "dm2"))
def test_full_log_summary_includes_codes_after_preview_and_tracks_original_frames(tmp_path, family):
    from cranediag import dm1

    address = 0x18FECA9A if family == "dm1" else 0x18FECB9A
    normal = address, SINGLE[1]
    late = address, "44 FF 45 23 29 02 FF FF"
    source = tmp_path / "全段报码.blf"
    write_log(source, [
        (0, 0, normal),
        (10, 1, normal),
        (20, 0, (address + 1, SINGLE[1])),
        (30, 0, normal),
        (40, 0, late),
        (50, 0, (address, "44 FF 45 23 27 84 FF FF")),
    ])
    inspect = dm1.inspect_dm1 if family == "dm1" else dm1.inspect_dm2
    report = inspect(source, limit=1)
    assert len(report["messages"]) == 1
    summary = report["dtc_summary"]
    assert summary["omitted_reports"] == 0
    groups = {(row["channel"], row["source_address"], row["spn"], row["fmi"]): row
              for row in summary["groups"]}
    assert set(groups) == {(0, 0x9A, 0x12345, 7), (1, 0x9A, 0x12345, 7),
                           (0, 0x9B, 0x12345, 7), (0, 0x9A, 0x12345, 9)}
    repeat = groups[(0, 0x9A, 0x12345, 7)]
    assert repeat["reports"] == 2
    assert repeat["first"]["frame_sequences"] == [1]
    assert repeat["last"]["frame_sequences"] == [4]
    assert groups[(0, 0x9A, 0x12345, 9)]["first"]["frame_sequences"] == [5]


def test_summary_limits_groups_without_losing_later_evidence_for_existing_group(tmp_path, monkeypatch):
    from cranediag import dm1

    monkeypatch.setattr(dm1, "SUMMARY_GROUP_LIMIT", 1)
    source = tmp_path / "summary-limit.blf"
    write_log(source, [(0, 0, SINGLE), (10, 1, SINGLE), (20, 1, SINGLE), (30, 0, SINGLE)])
    summary = dm1.inspect_dm1(source)["dtc_summary"]
    row, = summary["groups"]
    assert (summary["group_limit"], summary["omitted_reports"], row["reports"]) == (1, 2, 2)
    assert row["last"]["frame_sequences"] == [4]


def test_summary_uses_start_frame_order_when_bam_completes_after_single_frame(tmp_path):
    from cranediag.dm1 import inspect_dm1

    source = tmp_path / "交错报码.blf"
    write_log(source, [(0, 0, BAM), (10, 0, SINGLE), (30, 0, DT1), (60, 0, DT2)])
    group = inspect_dm1(source)["dtc_summary"]["groups"][0]
    assert group["reports"] == 2
    assert group["first"]["frame_sequences"] == [1, 3, 4]
    assert group["last"]["frame_sequences"] == [2]


def test_dm2_reads_historical_single_and_bam_separately_from_dm1(tmp_path):
    path = tmp_path / "history.blf"
    write_log(path, [
        (0, 0, SINGLE),
        (10, 0, (0x18FECB9A, SINGLE[1])),
        (20, 0, (0x18ECFF9A, "20 0A 00 02 FF CB FE 00")),
        (70, 0, DT1), (120, 0, DT2),
    ])
    historic = call("inspect-dm2", "--log", path)
    assert historic.returncode == 0, historic.stderr
    data = json.loads(historic.stdout)
    assert data["protocol"] == "J1939_DM2"
    assert data["stats"]["dm2_messages"] == 2
    assert [(m["pgn"], m["frame_sequences"]) for m in data["messages"]] == [(0xFECB, [2]), (0xFECB, [3, 4, 5])]
    active = call("inspect-dm1", "--log", path)
    assert active.returncode == 0, active.stderr
    assert json.loads(active.stdout)["stats"]["dm1_messages"] == 1


def test_auto_fault_inspection_scans_once_and_preserves_current_and_historical_evidence(tmp_path, monkeypatch):
    from cranediag import dm1
    from cranediag.adapters.file import FileSource

    path = tmp_path / "mixed.blf"
    write_log(path, [(0, 0, SINGLE), (10, 0, (0x18FECB9A, SINGLE[1])),
                     (20, 1, BAM), (30, 1, DT1), (40, 1, DT2)])
    frames = FileSource.frames
    scans = []

    def counted(source):
        scans.append(source.path)
        yield from frames(source)

    monkeypatch.setattr(FileSource, "frames", counted)
    auto = dm1.inspect_faults(path)
    assert scans == [path]
    assert auto["stats"]["scanned_frames"] == 5
    current, history = (auto["reports"][name] for name in ("DM1", "DM2"))
    assert [item["frame_sequences"] for item in current["messages"]] == [[1], [3, 4, 5]]
    assert [item["frame_sequences"] for item in history["messages"]] == [[2]]
    assert len({auto["source_sha256"], current["source_sha256"], history["source_sha256"]}) == 1

