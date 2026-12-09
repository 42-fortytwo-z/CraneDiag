from contextlib import contextmanager

from can import BLFReader

from cranediag import tsmaster_capture as ts


def test_sdk_configures_listen_only_before_connect_and_records_rx(tmp_path, monkeypatch):
    adapter = ts.Device(3, 0, b"test-CAN", b"device-1")
    calls = []

    def configure(channel, rate, listen, terminate):
        assert (channel, rate, listen, terminate) == (0, 500, True, False)
        calls.append("listen")
        return 0

    def start():
        assert calls == ["listen"]
        calls.append("open")
        return 0

    def receive(frames, count, channel, include_tx):
        assert calls == ["listen", "open"] and channel == 0 and not include_tx
        frames[0].identifier, frames[0].length, frames[0].properties = 0x18FECA00, 1, 4
        frames[0].data[0] = 0x42
        frames[1].identifier, frames[1].properties = 0x123, 1
        count._obj.value = 2
        calls.append("read")
        return 0

    api = {"tsapp_configure_baudrate_can": configure, "tsapp_connect": start,
           "tsfifo_receive_can_msgs": receive, "tsapp_disconnect": lambda: calls.append("close")}

    @contextmanager
    def sdk():
        yield api

    monkeypatch.setattr(ts, "sdk", sdk)
    monkeypatch.setattr(ts, "enumerate_devices", lambda _: [adapter])
    monkeypatch.setattr(ts, "bind", lambda driver, name, *_: driver.get(name, lambda *_: 0))

    result = ts.record(tmp_path, adapter, 500_000, channel=0, progress=None, cancelled=lambda: "read" in calls)

    assert calls == ["listen", "open", "read", "close"]
    assert result.summary["listen_only"] and result.summary["recorded"] == 1
    assert result.log.name == "tsmaster.blf"
    with BLFReader(result.log) as reader:
        frame, = list(reader)
    assert frame.is_rx and frame.is_extended_id and frame.arbitration_id == 0x18FECA00
    assert bytes(frame.data) == b"\x42"
