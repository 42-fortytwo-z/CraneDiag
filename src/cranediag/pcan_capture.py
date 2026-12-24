"""Inventory PEAK channels and record classical CAN through a listen-only client."""

from contextlib import contextmanager
from dataclasses import dataclass
from time import monotonic, sleep, time

from can import Message
from can.interfaces.pcan import basic

from .capture import record_hardware

PCANBasic = basic.PCANBasic
BITRATES = {125000: basic.PCAN_BAUD_125K, 250000: basic.PCAN_BAUD_250K,
            500000: basic.PCAN_BAUD_500K, 1000000: basic.PCAN_BAUD_1M}


@dataclass(frozen=True, slots=True)
class Channel:
    handle: int
    name: str
    available: bool


def _channels(driver):
    status, ports = driver.GetValue(basic.PCAN_NONEBUS, basic.PCAN_ATTACHED_CHANNELS)
    if status != basic.PCAN_ERROR_OK:
        raise RuntimeError(f"PCAN 通道枚举失败（0x{status:X}）")
    return [
        Channel(port.channel_handle, bytes(port.device_name).decode(errors="replace"),
                port.channel_condition == basic.PCAN_CHANNEL_AVAILABLE)
        for port in ports
    ]


def channels():
    return _channels(PCANBasic())


@contextmanager
def _listen(driver, selected, bitrate):
    handle = basic.TPCANHandle(selected)
    channel = next((item for item in _channels(driver) if item.handle == selected), None)
    if channel is None:
        raise ValueError("选定的 PCAN 通道已断开，请刷新设备。")
    if not channel.available:
        raise ValueError(f"{channel.name} 0x{selected:02X} 已被占用，请释放该通道后刷新。")
    status = driver.SetValue(handle, basic.PCAN_LISTEN_ONLY, basic.PCAN_PARAMETER_ON)
    if status != basic.PCAN_ERROR_OK:
        raise RuntimeError(f"设置 PCAN 只听模式失败（0x{status:X}）")
    status = driver.Initialize(handle, BITRATES[bitrate])
    if status != basic.PCAN_ERROR_OK:
        if status == basic.PCAN_ERROR_CAUTION:
            driver.Uninitialize(handle)
        raise RuntimeError(f"PCAN 通道初始化失败（0x{status:X}）")
    try:
        status, listen = driver.GetValue(handle, basic.PCAN_LISTEN_ONLY)
        if (status, listen) != (basic.PCAN_ERROR_OK, basic.PCAN_PARAMETER_ON):
            raise RuntimeError("PCAN 驱动未确认只听模式。")
        yield handle, channel
    finally:
        driver.Uninitialize(handle)


def _receive(driver, handle, writer, stats, duration, progress, cancelled):
    start = monotonic()
    first_stamp = None
    wall = 0
    next_update = 0
    stopped = False
    while duration is None or monotonic() - start < duration:
        if cancelled is not None and cancelled():
            stopped = True
            break
        status, frame, stamp = driver.Read(handle)
        if status == basic.PCAN_ERROR_QRCVEMPTY:
            sleep(.002)
            continue
        if status != basic.PCAN_ERROR_OK:
            stats["driver_error"] = f"0x{status:X}"
            break
        flags = frame.MSGTYPE
        if flags & (basic.PCAN_MESSAGE_STATUS.value | basic.PCAN_MESSAGE_ECHO.value):
            continue
        received_us = ((stamp.millis_overflow << 32) + stamp.millis) * 1000 + stamp.micros
        if first_stamp is None:
            first_stamp, wall = received_us, time()
        remote = bool(flags & basic.PCAN_MESSAGE_RTR.value)
        error = bool(flags & basic.PCAN_MESSAGE_ERRFRAME.value)
        message = Message(timestamp=wall + (received_us - first_stamp) / 1_000_000,
                          arbitration_id=frame.ID, channel=0, is_rx=True,
                          is_extended_id=bool(flags & basic.PCAN_MESSAGE_EXTENDED.value),
                          is_remote_frame=remote, is_error_frame=error, dlc=frame.LEN,
                          data=() if remote else frame.DATA[:frame.LEN])
        writer.on_message_received(message)
        stats["recorded"] += 1
        stats["error_frames"] += error
        if progress is not None and monotonic() >= next_update:
            progress({"recorded": stats["recorded"], "channels": {"0": stats["recorded"]}})
            next_update = monotonic() + .15
    stats["elapsed_s"] = round(monotonic() - start, 3)
    return stopped


def record(out, channel, bitrate, *, duration=5, progress=None, cancelled=None, symptom=None, recording=None):
    """Record until the deadline, or until cancelled when duration is None."""
    if bitrate not in BITRATES or (duration is not None and not 0 < duration <= 30):
        raise ValueError("请选择受支持的经典 CAN 波特率和采集时长。")
    if duration is None and cancelled is None:
        raise ValueError("手动停止采集需要提供停止条件。")
    driver = PCANBasic()
    with _listen(driver, channel, bitrate) as (handle, device):
        def receive(writer, stats):
            return _receive(driver, handle, writer, stats, duration, progress, cancelled)

        return record_hardware(out, "pcan", device.name, f"0x{channel:02X}", bitrate, duration, receive,
                               symptom=symptom, recording=recording)
