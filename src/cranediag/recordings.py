"""Continuous local recording with optional timestamped, independently readable parts."""
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re

import can

from .adapters.timestamps import CHINA, DAYS, MONTHS
from .profile import sha

FORMATS = {"blf": ("blf",), "asc": ("asc",), "both": ("blf", "asc")}
INTERVALS = (0, 1, 5, 10, 15, 30, 60)


@dataclass(frozen=True)
class RecordingOptions:
    format: str = "blf"
    prefix: str = ""
    dated: bool = False
    split: int = 0

    def validate(self):
        if self.format not in FORMATS or self.split not in INTERVALS:
            raise ValueError("请选择支持的报文格式和分段时长")
        if (len(self.prefix) > 48 or re.search(r'[<>:"/\\|?*\x00-\x1f]', self.prefix)
                or self.prefix.endswith((".", " "))):
            raise ValueError("文件名前缀最多 48 个字符，不能包含路径、特殊符号或以空格、句点结尾")
        return self

    def stem(self, backend, when):
        return "_".join(filter(None, (self.prefix.strip(), backend,
                                       when.strftime("%Y%m%d_%H%M%S") if self.dated else "")))

    @classmethod
    def load(cls, settings):
        if settings is None:
            return cls()
        try:
            return cls(settings.value("logging/format", "blf", type=str),
                       settings.value("logging/prefix", "", type=str),
                       settings.value("logging/dated", False, type=bool),
                       settings.value("logging/split", 0, type=int)).validate()
        except (TypeError, ValueError, OverflowError):
            return cls()

    def persist(self, settings):
        self.validate()
        if settings is not None:
            for key in ("format", "prefix", "dated", "split"):
                settings.setValue("logging/" + key, getattr(self, key))
            settings.sync()


class AscWriter(can.ASCWriter):
    def _format_header_datetime(self, dt):
        # Keep leading zeros for 001..099 ms. A locale-specific month can break other readers.
        local = datetime.fromtimestamp(round(dt.timestamp() * 1000) / 1000, CHINA)
        return (f"{DAYS[local.weekday()]} {MONTHS[local.month-1]} {local.day:02d} "
                f"{local:%H:%M:%S}.{local.microsecond // 1000:03d} {local.year}")


class LogBundle:
    def __init__(self, directory, options, backend, start):
        self.directory = Path(directory)
        self.options = options.validate()
        self.stem = options.stem(backend, start)
        self.extensions = FORMATS[options.format]
        self.stack = ExitStack()
        self.part = None
        self.part_files = []
        self.segments = 0
        self.first = self.last = None

    def _open(self, parent, stem, stack):
        files = []
        for ext in self.extensions:
            path = parent / f"{stem}.{ext}.part"
            writer = can.BLFWriter if ext == "blf" else AscWriter
            files.append((stack.enter_context(writer(path)), path))
        return files

    def __enter__(self):
        try:
            self.full = self._open(self.directory, self.stem, self.stack)
            if self.options.split:
                (self.directory / "分段报文").mkdir()
            return self
        except BaseException:
            self.stack.close()
            raise

    def _finish_part(self, ok=True):
        if self.part is not None:
            current, self.part = self.part, None
            current.close()
            if ok:
                for _, path in self.part_files:
                    path.rename(path.with_suffix(""))
            self.part_files = []

    def on_message_received(self, message):
        if self.first is None:
            self.first = message.timestamp
        self.last = message.timestamp
        for writer, _ in self.full:
            writer.on_message_received(message)
        if self.options.split:
            if self.part is None or message.timestamp >= self.boundary:
                self._finish_part()
                self.part = ExitStack()
                self.segments += 1
                self.boundary = message.timestamp + self.options.split * 60
                token = datetime.fromtimestamp(message.timestamp, CHINA).strftime("%H%M%S")
                self.part_files = self._open(self.directory / "分段报文",
                                             f"{self.stem}_{self.segments:04d}_{token}", self.part)
            for writer, _ in self.part_files:
                writer.on_message_received(message)

    def __exit__(self, typ, exc, tb):
        try:
            self._finish_part(typ is None)
        finally:
            self.stack.close()

    def commit(self, stats):
        stats.update(record_format=self.options.format, split_minutes=self.options.split,
                     segments=self.segments, files=[], timezone="UTC+08:00")
        if not stats["recorded"]:
            for _, path in self.full:
                path.unlink(missing_ok=True)
            return None
        for key, t in (("first_frame", self.first), ("last_frame", self.last)):
            stats[key] = datetime.fromtimestamp(t, CHINA).isoformat(timespec="milliseconds")
        for (_, pending), ext in zip(self.full, self.extensions, strict=True):
            name = self.stem if stats["state"] == "COMPLETE" else "partial"
            final = self.directory / f"{name}.{ext}"
            pending.rename(final)
            stats["files"].append({"name": final.name, "sha256": sha(final)})
        main = stats["files"][0]
        stats.update(log=main["name"], log_sha256=main["sha256"])
        return self.directory / main["name"]
