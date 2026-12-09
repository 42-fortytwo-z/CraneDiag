"""Local-file implementation for versioned diagnostic report exchange."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .contracts import ContractError, from_wire


def atomic_write(target, text):
    temp = None
    try:
        with NamedTemporaryFile(dir=target.parent, prefix=".cranediag-", suffix=".tmp",
                                mode="w", encoding="utf-8", delete=False) as f:
            temp = Path(f.name)
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        temp.replace(target)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def read_report(path):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ContractError("JSON 存在重复键")
        return data

    def reject_nonfinite(value):
        raise ContractError(f"非法 JSON 数字：{value}")

    with path.open("rb") as f:
        raw = f.read(16 * 1024**2 + 1)
    if len(raw) > 16 * 1024**2:
        raise ContractError("离线报告超过 16 MiB")
    return from_wire(json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique,
                                parse_constant=reject_nonfinite))
