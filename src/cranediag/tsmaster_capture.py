"""Receive classical CAN using the locally installed TSMaster SDK."""

import ctypes as ct
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from time import monotonic, sleep, time

from can import Message

from .capture import record_hardware

APP = b"CraneDiagService"
VENDORS = {2: "Vector", 3: "TOSUN", 5: "Kvaser", 6: "ZLG", 8: "TOSUN", 11: "TOSUN"}
TOSUN_MODELS = {
    "TC1001": 3, "TC1011": 5, "TC1002": 7, "TC1014": 8, "TC1026": 10,
    "TC1016": 11, "TC1012": 12, "TC1013": 13, "TC1034": 15, "TC1018": 16,
    "TC2115": 18, "TC1113": 20, "TC1114": 21, "TC1017": 23,
}


class HardwareInfo(ct.Structure):
    _pack_ = 1
    _fields_ = [("kind", ct.c_int32), ("index", ct.c_int32), ("vendor", ct.c_char * 32),
                ("name", ct.c_char * 32), ("serial", ct.c_char * 64)]


class Mapping(ct.Structure):
    _pack_ = 1
    _fields_ = [("app", ct.c_char * 32), ("logical", ct.c_int32), ("channel_type", ct.c_int32),
                ("kind", ct.c_int32), ("index", ct.c_int32), ("physical", ct.c_int32),
                ("subtype", ct.c_int32), ("name", ct.c_char * 32), ("disabled", ct.c_uint8)]


class CanFrame(ct.Structure):
    _pack_ = 1
    _fields_ = [("channel", ct.c_uint8), ("properties", ct.c_uint8), ("length", ct.c_uint8),
                ("reserved", ct.c_uint8), ("identifier", ct.c_int32), ("timestamp", ct.c_uint64),
                ("data", ct.c_uint8 * 8)]


@dataclass(frozen=True, slots=True)
class Device:
    kind: int
    index: int
    name: bytes
    serial: bytes

    @property
    def label(self):
        model = self.name.decode("utf-8", errors="replace")
        return f"{VENDORS[self.kind]} · {model} · {self.index + 1}"


def sdk_path():
    if sys.platform != "win32":
        return None
    import winreg

    roots = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "TSMaster",
             Path(r"D:\TSMaster")]
    uninstall = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, uninstall, 0, winreg.KEY_READ | view) as key:
                for index in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        with winreg.OpenKey(key, winreg.EnumKey(key, index)) as entry:
                            if "tsmaster" in winreg.QueryValueEx(entry, "DisplayName")[0].lower():
                                roots.append(Path(winreg.QueryValueEx(entry, "InstallLocation")[0]))
                    except (OSError, TypeError, AttributeError):
                        continue
        except OSError:
            continue
    for root in roots:
        candidate = root / "bin64" / "libTSMaster.dll"
        if root.is_absolute() and candidate.is_file():
            return candidate
    return None


def bind(driver, name, argtypes, restype=ct.c_int32):
    function = getattr(driver, name)
    function.argtypes = argtypes
    function.restype = restype
    return function


def checked(operation, result, driver=None):
    if result:
        description = ct.c_char_p()
        if driver is not None and hasattr(driver, "tsapp_get_error_description"):
            explain = bind(driver, "tsapp_get_error_description", [ct.c_int32, ct.POINTER(ct.c_char_p)])
            explain(result, ct.byref(description))
        detail = description.value.decode("utf-8", errors="replace") if description.value else str(result)
        raise RuntimeError(f"TSMaster {operation}失败 · {detail}")


@contextmanager
def sdk():
    path = sdk_path()
    if path is None:
        raise RuntimeError("同星、ZLG、Vector、Kvaser 需要安装 64 位 TSMaster 和对应厂商驱动。")
    directory = Path.cwd()
    try:
        with os.add_dll_directory(str(path.parent)):
            driver = ct.WinDLL(str(path))
            initialize = bind(driver, "initialize_lib_tsmaster", [ct.c_char_p], None)
            finalize = bind(driver, "finalize_lib_tsmaster", [], None)
            initialize(APP)
            try:
                detect = bind(driver, "tsapp_set_vendor_detect_preferences", [ct.c_bool] * 7, None)
                detect(True, True, False, True, True, False, False)
                yield driver
            finally:
                finalize()
    finally:
        os.chdir(directory)


def enumerate_devices(driver):
    enumerate_hw = bind(driver, "tsapp_enumerate_hw_devices", [ct.POINTER(ct.c_int32)])
    get_info = bind(driver, "tsapp_get_hw_info_by_index", [ct.c_int32, ct.POINTER(HardwareInfo)])
    count = ct.c_int32(0)
    checked("识别设备", enumerate_hw(ct.byref(count)))
    devices = []
    for index in range(count.value):
        item = HardwareInfo()
        checked("读取设备信息", get_info(index, ct.byref(item)))
        if item.kind in VENDORS:
            devices.append(Device(item.kind, item.index, item.name, item.serial))
    return devices


def devices():
    with sdk() as driver:
        return enumerate_devices(driver)


def receive(driver, writer, stats, progress, cancelled):
    read = bind(driver, "tsfifo_receive_can_msgs",
                [ct.POINTER(CanFrame), ct.POINTER(ct.c_int32), ct.c_int32, ct.c_bool])
    frames = (CanFrame * 256)()
    started = monotonic()
    origin = next_update = None
    wall = time()
    while not cancelled():
        count = ct.c_int32(len(frames))
        code = read(frames, ct.byref(count), 0, False)
        if code or not 0 <= count.value <= len(frames):
            stats["driver_error"] = str(code) if code else "接收数量无效"
            break
        if not count.value:
            sleep(.003)
            continue
        for frame in frames[:count.value]:
            flags = frame.properties
            if flags & 1:
                continue
            if origin is None:
                origin, wall = frame.timestamp, time()
            remote = bool(flags & 2)
            error = bool(flags & 128)
            length = min(frame.length, 8)
            writer.on_message_received(Message(timestamp=wall + (frame.timestamp - origin) / 1_000_000,
                                               channel=0, is_rx=True, is_error_frame=error,
                                               is_remote_frame=remote, is_extended_id=bool(flags & 4),
                                               arbitration_id=frame.identifier & 0x1FFFFFFF,
                                               dlc=length, data=() if remote else frame.data[:length]))
            stats["recorded"] += 1
            stats["error_frames"] += error
        now = monotonic()
        if progress is not None and (next_update is None or now >= next_update):
            progress({"recorded": stats["recorded"]})
            next_update = now + .15
    stats["elapsed_s"] = round(monotonic() - started, 3)
    return cancelled()


def record(out, device, bitrate, *, channel, progress, cancelled, symptom=None, recording=None):
    with sdk() as driver:
        if device not in enumerate_devices(driver):
            raise RuntimeError("设备已断开，请重新识别。")
        checked("设置 CAN 通道", bind(driver, "tsapp_set_can_channel_count", [ct.c_int32])(1))
        checked("关闭 LIN 通道", bind(driver, "tsapp_set_lin_channel_count", [ct.c_int32])(0))
        subtype = -1
        if device.kind in (3, 8, 11):
            name = device.name.decode("ascii", errors="ignore").upper()
            subtype = next((kind for model, kind in TOSUN_MODELS.items() if model in name), -1)
        mapping = Mapping(app=APP, kind=device.kind, index=device.index, physical=channel,
                          subtype=subtype, name=device.name)
        checked("映射 CAN 通道", bind(driver, "tsapp_set_mapping", [ct.POINTER(Mapping)])(ct.byref(mapping)))
        config = bind(driver, "tsapp_configure_baudrate_can", [ct.c_int32, ct.c_float, ct.c_bool, ct.c_bool])
        checked("启用只听", config(0, bitrate / 1000, True, False))
        bind(driver, "tsfifo_enable_receive_fifo", [], None)()
        checked("连接设备", bind(driver, "tsapp_connect", [])(), driver)
        try:
            return record_hardware(out, "tsmaster", device.label, str(channel + 1), bitrate, None,
                                   lambda writer, stats: receive(driver, writer, stats, progress, cancelled),
                                   symptom=symptom, recording=recording)
        finally:
            bind(driver, "tsapp_disconnect", [])()
