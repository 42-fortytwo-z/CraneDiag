"""Read-only BLF/ASC adapter. Device adapters may later implement FrameSource."""
from decimal import Decimal
from pathlib import Path

import can
from can.io.blf import BLFParseError

from ..domain.frames import Frame


class FileSource:
    def __init__(self, path: Path, guard=lambda: None):
        self.path, self.guard = path, guard
        self.stats = {"read": 0}
        self.start = None

    @property
    def timestamp_kind(self):
        return "relative" if self.path.suffix.lower() == ".asc" else "absolute"

    def validate(self):
        if self.path.suffix.lower() not in (".asc", ".blf") or not self.path.is_file():
            raise ValueError("请选择有效的 .blf 或 .asc 文件")
        if self.path.stat().st_size > 512 * 1024**2:
            raise ValueError("M1 单文件上限 512 MiB")

    def frames(self):
        last = None
        try:
            with can.LogReader(self.path) as reader:
                if self.timestamp_kind == "absolute" and reader.file_size > self.path.stat().st_size:
                    raise ValueError("BLF 文件不完整：小于文件头声明的长度")
                for seq, message in enumerate(reader, 1):
                    self.guard()
                    self.stats["read"] = seq
                    clock = Decimal(str(message.timestamp))
                    if not clock.is_finite():
                        self.stats["invalid_timestamp"] = self.stats.get("invalid_timestamp", 0) + 1
                        continue
                    if self.start is None:
                        self.start = clock
                    t = round((clock - self.start) * 1_000_000_000)
                    if last is not None and t < last:
                        self.stats["out_of_order"] = self.stats.get("out_of_order", 0) + 1
                        continue
                    last = t
                    yield Frame(seq, t, str(clock), message.channel, message.arbitration_id,
                                message.is_extended_id, message.is_fd, message.is_error_frame,
                                message.is_remote_frame, message.is_rx, message.dlc, bytes(message.data))
        except BLFParseError as exc:
            raise ValueError(f"BLF 文件无法解析：{exc}") from exc
