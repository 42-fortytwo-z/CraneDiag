import json

import can
import pytest

from test_cli import call

REQ = 0x7E0
RES = 0x7E8


def log_uds(path, entries):
    with can.Logger(path) as writer:
        for time_ms, channel, identifier, payload in entries:
            writer.on_message_received(can.Message(
                timestamp=1_700_000_000 + time_ms / 1000, channel=channel,
                arbitration_id=identifier, is_extended_id=False,
                data=bytes.fromhex(payload), check=True,
            ))


def responses(result):
    return [event for event in result["messages"] if event["state"] == "POSITIVE_RESPONSE"]


@pytest.mark.parametrize("extension", (".asc", ".blf"))
def test_cli_reassembles_uds_response_without_transmitting(tmp_path, extension):
    path = tmp_path / f"中文诊断样例{extension}"
    log_uds(path, [
        (0, 0, REQ, "03 19 02 FF"),
        (50, 0, RES, "10 0B 59 02 FF 12 34 56"),
        (55, 0, REQ, "30 00 00"),
        (60, 0, RES, "21 09 AB CD EF 08"),
    ])
    run = call("inspect-uds", "--log", path, "--request-id", hex(REQ), "--response-id", hex(RES))
    assert run.returncode == 0, run.stderr
    data = json.loads(run.stdout)
    answer, = responses(data)
    assert answer["channel"] == 0
    assert answer["request_frames"] == [1]
    assert answer["frame_sequences"] == [2, 4]
    assert answer["payload_hex"] == "5902ff12345609abcdef08"
    assert answer["details"]["status_availability"] == 255
    assert answer["details"]["dtcs"] == [{"dtc": "123456", "status": 9}, {"dtc": "ABCDEF", "status": 8}]
    assert data["stats"]["flow_control_frames"] == 1


def test_pending_and_negative_did_responses(tmp_path):
    from cranediag.uds import inspect_uds

    path = tmp_path / "pending.blf"
    log_uds(path, [
        (0, 1, REQ, "03 22 F1 90"), (25, 1, RES, "03 7F 22 78"),
        (1250, 1, RES, "03 7F 22 31"),
        (1500, 1, REQ, "03 22 F1 90"), (1510, 1, RES, "05 62 F1 90 12 34"),
    ])
    result = inspect_uds(path, REQ, RES)
    pending, negative = [m for m in result["messages"] if m["state"] in ("RESPONSE_PENDING", "NEGATIVE_RESPONSE")]
    assert (pending["details"]["nrc"], negative["details"]["nrc"]) == (120, 49)
    assert pending["request_frames"] == negative["request_frames"] == [1]
    assert responses(result)[0]["details"] == {"did": 0xF190, "data_hex": "1234"}
    assert result["stats"]["states"].get("REQUEST_TIMEOUT", 0) == 0


def test_uds_timeout_eof_and_channel_isolation(tmp_path):
    from cranediag.uds import inspect_uds

    path = tmp_path / "timing.blf"
    log_uds(path, [
        (0, 0, REQ, "03 19 01 FF"), (10, 1, RES, "06 59 01 0F 01 00 02"),
        (1100, 0, 0x321, "00"), (1130, 0, REQ, "02 19 0A"),
    ])
    result = inspect_uds(path, REQ, RES)
    assert not responses(result)
    assert result["stats"]["states"]["UNMATCHED_RESPONSE"] == 1
    assert result["stats"]["states"]["REQUEST_TIMEOUT"] == 1
    assert result["stats"]["states"]["REQUEST_EOF"] == 1


@pytest.mark.parametrize(("followup", "state"), [
    ([(50, 0, RES, "22 09 AB CD EF 08")], "ISOTP_SEQUENCE"),
    ([(50, 0, RES, "21 09 AB")], "ISOTP_LENGTH"),
    ([(1200, 0, RES, "21 09 AB CD EF 08")], "ISOTP_TIMEOUT"),
    ([], "ISOTP_EOF"),
])
def test_uds_incomplete_isotp_yields_no_decoded_dtcs(tmp_path, followup, state):
    from cranediag.uds import inspect_uds

    path = tmp_path / "transport.blf"
    log_uds(path, [(0, 0, REQ, "03 19 02 FF"), (20, 0, RES, "10 0B 59 02 FF 12 34 56"), *followup])
    result = inspect_uds(path, REQ, RES)
    assert result["stats"]["states"][state] == 1
    assert not responses(result)
    if state in ("ISOTP_SEQUENCE", "ISOTP_LENGTH"):
        evidence = next(event for event in result["messages"] if event["state"] == state)
        assert evidence["frame_sequences"] == [2, 3]


def test_uds_reassembles_after_consecutive_frame_number_wrap(tmp_path):
    from cranediag.uds import inspect_uds

    path = tmp_path / "sequence-wrap.asc"
    value = bytes(range(120))
    payload = bytes.fromhex("62 F1 90") + value
    first = bytes((0x10, len(payload))) + payload[:6]
    parts = [(0, 1, REQ, "03 22 F1 90"), (50, 1, RES, first.hex())]
    for number, offset in enumerate(range(6, len(payload), 7), 1):
        segment = bytes((0x20 | (number & 0x0F),)) + payload[offset:offset + 7]
        parts.append((50 + number * 90, 1, RES, segment.hex()))
    log_uds(path, parts)
    answer, = responses(inspect_uds(path, REQ, RES))
    assert answer["details"] == {"did": 0xF190, "data_hex": value.hex()}
    assert answer["frame_sequences"] == list(range(2, len(parts) + 1))


def test_uds_count_supported_dtcs_and_disallowed_service(tmp_path):
    from cranediag.uds import inspect_uds

    path = tmp_path / "count.blf"
    log_uds(path, [
        (0, 0, REQ, "03 19 01 FF"), (30, 0, RES, "06 59 01 FF 01 01 02"),
        (40, 0, REQ, "02 19 0A"), (60, 0, RES, "03 59 0A FF"),
        (70, 0, REQ, "04 2E F1 90 8B"),
    ])
    result = inspect_uds(path, REQ, RES)
    count, listed = responses(result)
    assert count["details"]["dtc_count"] == 258
    assert listed["details"]["dtcs"] == []
    ignored = next(event for event in result["messages"] if event["state"] == "UNSUPPORTED_REQUEST")
    assert ignored["service"] == 0x2E
    assert "payload_hex" not in ignored

