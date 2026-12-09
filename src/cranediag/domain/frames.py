"""Normalized source records; no Qt, CAN driver, storage or platform dependency."""
from dataclasses import dataclass
from typing import Iterator, Protocol


class ReplayCancelled(Exception):
    """Offline analysis was interrupted by the operator."""


@dataclass(frozen=True, slots=True)
class Frame:
    sequence: int
    t_ns: int
    source_timestamp: str
    channel: int | str | None
    arbitration_id: int
    is_extended_id: bool
    is_fd: bool
    is_error_frame: bool
    is_remote_frame: bool
    is_rx: bool
    dlc: int
    data: bytes


class FrameSource(Protocol):
    def frames(self) -> Iterator[Frame]: ...
