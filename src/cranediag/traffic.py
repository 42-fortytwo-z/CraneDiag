"""Observe CAN frame intervals in a local capture, without a DBC or vehicle rules."""

from contextlib import contextmanager
from dataclasses import dataclass

from . import __version__
from .adapters.file import FileSource
from .capture import read_capture_quality
from .domain.frames import ReplayCancelled
from .profile import sha

MAX_STREAMS = 4096


@dataclass(slots=True)
class Intervals:
    first_time: int
    last_time: int
    first_frame: int
    last_frame: int
    frames: int = 1
    minimum: int | None = None
    maximum: int | None = None
    extremes: tuple[int, int] | None = None
    same_time: int = 0

    def add(self, frame):
        interval = frame.t_ns - self.last_time
        if self.minimum is None or interval < self.minimum:
            self.minimum = interval
        if self.maximum is None or interval > self.maximum:
            self.maximum = interval
            self.extremes = (self.last_frame, frame.sequence)
        self.same_time += interval == 0
        self.frames += 1
        self.last_time, self.last_frame = frame.t_ns, frame.sequence

    def summary(self):
        intervals = self.frames - 1
        mean = (self.last_time - self.first_time) / intervals if intervals else None
        return {"frames": self.frames, "first_frame": self.first_frame, "last_frame": self.last_frame,
                "first_time_ns": self.first_time, "last_time_ns": self.last_time,
                "intervals": intervals, "same_timestamp_intervals": self.same_time,
                "min_interval_ns": self.minimum, "max_interval_ns": self.maximum, "mean_interval_ns": mean,
                "max_interval_frames": list(self.extremes) if self.extremes is not None else []}


def stream_key(frame):
    return frame.channel, frame.arbitration_id, frame.is_extended_id, frame.is_fd, frame.is_rx


@contextmanager
def checked_log(log, cancelled):
    """Scan an unchanged source and pair observations with its log fingerprint."""
    def guard():
        if cancelled is not None and cancelled():
            raise ReplayCancelled()

    guard()
    source = FileSource(log, guard)
    source.validate()
    initial = log.stat()
    digest = sha(log)
    guard()
    yield source, digest
    guard()
    current = log.stat()
    if (initial.st_size, initial.st_mtime_ns, initial.st_ino) != (current.st_size, current.st_mtime_ns, current.st_ino):
        raise ValueError("日志在扫描期间发生变化，请选择已完成的录制。")


def inspect_traffic(log, *, cancelled=None):
    groups = {}
    data_frames = error_frames = remote_frames = untracked = 0
    with checked_log(log, cancelled) as (source, digest):
        for frame in source.frames():
            if frame.is_error_frame:
                error_frames += 1
                continue
            if frame.is_remote_frame:
                remote_frames += 1
                continue
            data_frames += 1
            key = stream_key(frame)
            group = groups.get(key)
            if group is not None:
                group.add(frame)
            elif len(groups) < MAX_STREAMS:
                groups[key] = Intervals(frame.t_ns, frame.t_ns, frame.sequence, frame.sequence)
            else:
                untracked += 1
    streams = [
        {"channel": channel, "can_id": identifier, "extended": extended, "fd": fd,
         "direction": "RX" if is_rx else "TX", **group.summary()}
        for (channel, identifier, extended, fd, is_rx), group in groups.items()
    ]
    stats = {
        "scanned_frames": source.stats["read"], "data_frames": data_frames, "error_frames": error_frames,
        "remote_frames": remote_frames, "stream_count": len(streams), "stream_limit": MAX_STREAMS,
        "untracked_data_frames": untracked,
        "reader_quality": {key: count for key, count in source.stats.items() if key != "read"},
    }
    quality = read_capture_quality(log, digest)
    if quality is not None:
        stats["capture_quality"] = quality
    return {"schema_version": "1.0", "app_version": __version__, "source": log.name,
            "source_sha256": digest, "timestamp_kind": source.timestamp_kind, "stats": stats, "streams": streams}
