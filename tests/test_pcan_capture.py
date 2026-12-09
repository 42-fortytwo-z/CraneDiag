from types import SimpleNamespace

import can
import pytest
from can.interfaces.pcan import basic

from cranediag import pcan_capture as pcan


class Driver:
    def __init__(self, condition):
        self.condition = condition
        self.calls = []

    def GetValue(self, channel, parameter):
        if parameter == basic.PCAN_ATTACHED_CHANNELS:
            return 0, [SimpleNamespace(channel_handle=0x51, device_name=b"PCAN-USB", channel_condition=self.condition)]
        assert parameter == basic.PCAN_LISTEN_ONLY
        return 0, basic.PCAN_PARAMETER_ON

    def SetValue(self, channel, parameter, value):
        assert parameter == basic.PCAN_LISTEN_ONLY and value == basic.PCAN_PARAMETER_ON
        self.calls.append("listen")
        return 0

    def Initialize(self, channel, bitrate):
        self.calls.append("open")
        return 0

    def Read(self, channel):
        self.calls.append("read")
        return (0, SimpleNamespace(ID=0x18FECAEF, MSGTYPE=2, LEN=2, DATA=(0x12, 0x34)),
                SimpleNamespace(millis=5, millis_overflow=0, micros=20))

    def Uninitialize(self, channel):
        self.calls.append("close")
        return 0


def test_pcan_records_blf_only_after_confirming_listen_only(tmp_path, monkeypatch):
    driver = Driver(basic.PCAN_CHANNEL_AVAILABLE)
    monkeypatch.setattr(pcan, "PCANBasic", lambda: driver)
    observed = []
    result = pcan.record(tmp_path, 0x51, 250000, progress=observed.append, cancelled=lambda: bool(observed))
    assert driver.calls == ["listen", "open", "read", "close"]
    assert result.summary["listen_only"] and result.summary["recorded"] == 1
    with can.BLFReader(result.log) as reader:
        message, = list(reader)
    assert message.arbitration_id == 0x18FECAEF and bytes(message.data) == b"\x12\x34"


def test_pcan_occupied_channel_is_reported_without_initializing(tmp_path, monkeypatch):
    driver = Driver(basic.PCAN_CHANNEL_OCCUPIED)
    monkeypatch.setattr(pcan, "PCANBasic", lambda: driver)
    assert not pcan.channels()[0].available
    with pytest.raises(ValueError, match="占用"):
        pcan.record(tmp_path, 0x51, 250000)
    assert not driver.calls


def test_manual_pcan_captures_past_old_time_limit_and_finalizes_on_stop(tmp_path, monkeypatch):
    driver = Driver(basic.PCAN_CHANNEL_AVAILABLE)
    monkeypatch.setattr(pcan, "PCANBasic", lambda: driver)
    monkeypatch.setattr(pcan, "monotonic", lambda: driver.calls.count("read") * 20)

    result = pcan.record(tmp_path, 0x51, 500000, duration=None,
                         cancelled=lambda: driver.calls.count("read") == 3)

    assert driver.calls[-1] == "close"
    assert result.summary["recorded"] == 3
    assert result.summary["elapsed_s"] == 60
    assert result.summary["duration_s"] is None
    assert result.summary["state"] == "COMPLETE"
    assert result.log.name == "pcan.blf"


def test_empty_capture_keeps_unmatched_symptom_note(tmp_path, monkeypatch):
    import json

    driver = Driver(basic.PCAN_CHANNEL_AVAILABLE)
    monkeypatch.setattr(pcan, "PCANBasic", lambda: driver)
    note = {"text": "间歇有异响", "rule": None}
    result = pcan.record(tmp_path, 0x51, 500000, duration=None, cancelled=lambda: True, symptom=note)
    assert result.log is None and result.summary["state"] == "INCOMPLETE"
    assert json.loads(result.report.with_name("symptom_input.json").read_text(encoding="utf-8")) == note
    assert driver.calls == ["listen", "open", "close"]
