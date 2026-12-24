"""Receive and record the in-process DEMO buses used for M3 verification."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
from queue import Empty, Full, Queue
from tempfile import mkdtemp
from threading import Event
from time import monotonic
from uuid import uuid4

from can import BLFWriter
from can.interfaces.virtual import VirtualBus

from .demo import sample_frames
from .editions import resource_root
from .profile import sha
from .adapters.timestamps import CHINA
from .recordings import LogBundle, RecordingOptions
from .storage import atomic_write

CHANNELS = (0, 1)


@dataclass(frozen=True, slots=True)
class CaptureResult:
    log: Path | None
    report: Path
    summary: dict


class VirtualReceiver:
    """Receive-only application surface over an explicitly virtual backend."""

    def __init__(self, transport, channel):
        self._bus = VirtualBus(channel=transport, rx_queue_size=1)
        self._channel = channel

    def recv(self, timeout):
        message = self._bus.recv(timeout)
        if message is not None:
            message.channel = self._channel
        return message

    def close(self):
        self._bus.shutdown()


def inputs():
    return [{"backend": "virtual", "name": "DEMO", "channels": list(CHANNELS),
             "simulation": True, "hardware_verified": False}]


def _transfer(frames, buffer, stop):
    received = dropped = timeouts = 0
    with ExitStack() as stack:
        pair = {}
        for channel in CHANNELS:
            transport = f"cranediag-demo-{uuid4()}-{channel}"
            receiver = VirtualReceiver(transport, channel)
            stack.callback(receiver.close)
            simulator = stack.enter_context(VirtualBus(channel=transport, preserve_timestamps=True))
            pair[channel] = (receiver, simulator)
        start = monotonic()
        first = None
        for frame in frames:
            if first is None:
                first = frame.timestamp
            if stop.wait(max(0, start + (frame.timestamp - first) - monotonic())):
                break
            receiver, simulator = pair[frame.channel]
            simulator.send(frame, timeout=.05)
            observed = receiver.recv(.05)
            if observed is None:
                timeouts += 1
                continue
            received += 1
            try:
                buffer.put_nowait(observed)
            except Full:
                dropped += 1
    return received, dropped, timeouts


def _record(writer, frames, stats, buffer_size, progress, cancelled):
    stop = Event()
    if cancelled is not None and cancelled():
        stop.set()
    buffer = Queue(maxsize=buffer_size)
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="cranediag-demo") as executor:
        future = executor.submit(_transfer, frames, buffer, stop)
        try:
            while True:
                if cancelled is not None and cancelled():
                    stop.set()
                try:
                    message = buffer.get(timeout=.05)
                except KeyboardInterrupt:
                    stop.set()
                    continue
                except Empty:
                    if future.done() and buffer.empty():
                        break
                    continue
                writer.on_message_received(message)
                stats["recorded"] += 1
                stats["channels"][str(message.channel)] += 1
                stats["error_frames"] += int(message.is_error_frame)
                if progress is not None:
                    progress({"recorded": stats["recorded"], "channels": dict(stats["channels"])})
            future.result()
        finally:
            stopped = stop.is_set()
            stop.set()
            if future.exception() is None:
                stats["received"], stats["queue_dropped"], stats["receive_timeouts"] = future.result()
    return stopped


def read_capture_quality(log, source_hash):
    """Associate a generated recording only with its matching capture metadata."""
    if log.suffix.lower() not in (".asc", ".blf"):
        return None
    try:
        with log.with_name("capture.json").open("rb") as source:
            raw = source.read(4097)
        if len(raw) > 4096:
            return None
        data = json.loads(raw)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or data.get("state") not in ("COMPLETE", "STOPPED", "INCOMPLETE"):
        return None
    primary = data.get("log") == log.name and data.get("log_sha256") == source_hash
    files = data.get("files")
    recorded = isinstance(files, list) and any(isinstance(item, dict) and item.get("name") == log.name
                                                and item.get("sha256") == source_hash for item in files)
    virtual = data.get("backend") == "virtual" and data.get("simulation") is True
    physical = (data.get("backend") in ("pcan", "tsmaster") and data.get("simulation") is False
                and data.get("listen_only") is True)
    if not ((virtual and primary and log.name in ("virtual.blf", "partial.blf"))
            or (physical and (recorded or (primary and log.name in ("pcan.blf", "tsmaster.blf", "partial.blf"))))):
        return None
    counts = ("received", "recorded", "queue_dropped", "receive_timeouts")
    if any(type(data.get(key)) is not int or data[key] < 0 for key in counts):
        return None
    return {**{key: data[key] for key in counts}, "state": data["state"], "driver_dropped": None}


def record_hardware(out, backend, device, channel, bitrate, duration, receive, *, symptom=None, recording=None):
    """Save recordings in a unique folder and retain recoverable files on write failure."""
    options = (recording or RecordingOptions()).validate()
    start = datetime.now(CHINA)
    directory = Path(mkdtemp(prefix=f"CraneDiag-{backend.upper()}-{start:%Y%m%d_%H%M%S}-", dir=Path(out).resolve()))
    if symptom:
        atomic_write(directory / "symptom_input.json", json.dumps(symptom, ensure_ascii=False, indent=2) + "\n")
    report = directory / "capture.json"
    stats = {
        "backend": backend, "simulation": False, "listen_only": True, "bitrate": bitrate,
        "device": device, "hardware_channel": channel, "duration_s": duration,
        "received": 0, "recorded": 0, "error_frames": 0, "queue_dropped": 0,
        "receive_timeouts": 0, "driver_dropped": None, "driver_error": None,
        "log": None, "log_sha256": None, "state": "FAILED",
    }
    log = None
    try:
        with LogBundle(directory, options, backend, start) as writer:
            stopped = receive(writer, stats)
        stats["received"] = stats["recorded"]
        stats["channels"] = {"0": stats["recorded"]}
        if stopped and duration is not None:
            stats["state"] = "STOPPED"
        elif stats["driver_error"] or not stats["recorded"]:
            stats["state"] = "INCOMPLETE"
        else:
            stats["state"] = "COMPLETE"
        log = writer.commit(stats)
        atomic_write(report, json.dumps(stats, ensure_ascii=False, indent=2) + "\n")
    except OSError as exc:
        raise OSError(f"录制写入失败，已保留现场文件。请检查 {directory} · {exc}") from exc
    return CaptureResult(log, report, stats)


def record_demo(out: Path, *, case="abnormal", buffer_size=256, progress=None, cancelled=None):
    if type(buffer_size) is not int or buffer_size < 1:
        raise ValueError("录制队列容量必须为正整数")
    frames = sample_frames(resource_root() / "profiles/demo", case)
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    directory = Path(mkdtemp(prefix="CraneDiag-DEMO-", dir=out))
    pending = directory / "recording.part"
    report = directory / "capture.json"
    log = None
    stats = {"simulation": True, "backend": "virtual", "case": case, "state": "FAILED",
             "log": None, "log_sha256": None, "received": 0, "recorded": 0, "error_frames": 0,
             "queue_dropped": 0,
             "receive_timeouts": 0, "driver_dropped": None, "channels": {"0": 0, "1": 0}}
    try:
        with BLFWriter(pending) as writer:
            stopped = _record(writer, frames, stats, buffer_size, progress, cancelled)
        stats["state"] = "STOPPED" if stopped else "COMPLETE"
        if not stopped and (stats["queue_dropped"] or stats["receive_timeouts"] or not stats["recorded"]):
            stats["state"] = "INCOMPLETE"
        if stats["recorded"]:
            log = directory / ("virtual.blf" if stats["state"] == "COMPLETE" else "partial.blf")
            pending.replace(log)
            stats.update(log=log.name, log_sha256=sha(log))
        else:
            pending.unlink()
        atomic_write(report, json.dumps(stats, ensure_ascii=False, indent=2) + "\n")
    except (Exception, KeyboardInterrupt) as exc:
        stats.update(state="FAILED", log=None, log_sha256=None, error=str(exc))
        try:
            pending.unlink(missing_ok=True)
            if log is not None:
                log.unlink(missing_ok=True)
            atomic_write(report, json.dumps(stats, ensure_ascii=False, indent=2) + "\n")
        except OSError as cleanup_error:
            exc.add_note(f"无法保存失败状态：{cleanup_error}")
        raise
    return CaptureResult(log, report, stats)
