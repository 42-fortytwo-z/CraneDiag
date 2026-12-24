"""Extract fault indications with explicit DBC enumerations from captured frames."""

from collections import defaultdict
from hashlib import sha256
import re

import cantools
from cantools.database.can import Message
from cantools.database.errors import DecodeError

MAX_FILES = 16
FAULT_LEVELS = {
    (1, "level 1-light fault"): "一级故障",
    (2, "level 2-more severe fault"): "二级故障",
    (3, "level3-most severe fault"): "三级故障",
}
MAX_DBC_BYTES = 4 * 1024**2
GROUP_LIMIT = 2000
FAULT_NAME = re.compile(r"fault|fult|flt|err|dtc", re.IGNORECASE)
NORMAL = {"normal", "no fault", "no error", "正常", "无故障"}
FAULT = {
    "fault", "error", "故障", "异常", "一级故障", "二级故障", "三级故障",
    "过温故障", "粘连故障", "黏连故障", "闭合异常", "断开异常",
}


def _choices(signal):
    return {value: str(label).strip() for value, label in (signal.choices or {}).items()}


def _positions(signal):
    if signal.byte_order == "little_endian":
        return set(range(signal.start, signal.start + signal.length))
    bit, positions = signal.start, set()
    for _ in range(signal.length):
        positions.add(bit)
        bit = bit + 15 if bit % 8 == 0 else bit - 1
    return positions


def _layout(message):
    return message.name, tuple(sorted(
        (signal.name, signal.start, signal.length, signal.byte_order, signal.is_signed, signal.is_float,
         signal.is_multiplexer, signal.multiplexer_signal or "", tuple(signal.multiplexer_ids or ()),
         tuple(sorted(_choices(signal).items()))) for signal in message.signals
    ))


def _fault_signals(message):
    if (message.is_multiplexed() or not 1 <= message.length <= 64
            or any(not 1 <= signal.length <= message.length * 8 for signal in message.signals)):
        return [], {}
    positions = {signal.name: _positions(signal) for signal in message.signals}
    signals, rules = [], {}
    for signal in message.signals:
        if signal.is_float or not FAULT_NAME.search(signal.name):
            continue
        choices = _choices(signal)
        if choices.get(0, "").casefold() not in NORMAL:
            continue
        active = {value: text for value, text in choices.items() if text.casefold() in FAULT}
        active.update({value: FAULT_LEVELS[value, text.casefold()] for value, text in choices.items()
                       if (value, text.casefold()) in FAULT_LEVELS})
        own = positions[signal.name]
        if (not active or not own.issubset(range(message.length * 8))
                or any(own & bits for name, bits in positions.items() if name != signal.name)):
            continue
        comment = str(signal.comment or "").strip().splitlines()
        description = re.split(r"\s*0\s*[:：]", comment[0], maxsplit=1)[0].strip() if comment else ""
        signals.append(signal)
        rules[signal.name] = (description or signal.name, active)
    return signals, rules


class DbcFaultObserver:
    def __init__(self, paths):
        self.files, self.decoders, self.conflicts, self.groups = [], {}, set(), {}
        self.matched_frames = self.ambiguous_frames = self.decode_errors = self.omitted_reports = 0
        self.error = None
        try:
            self._load(paths)
        except (OSError, ValueError, cantools.errors.Error, cantools.database.UnsupportedDatabaseFormatError) as exc:
            self.error = str(exc)
            self.decoders.clear()
            self.conflicts.clear()

    def _load(self, paths):
        if len(paths) > MAX_FILES:
            raise ValueError("最多支持 16 个车型 DBC 文件。")
        definitions = defaultdict(list)
        for path in paths:
            with path.open("rb") as source:
                raw = source.read(MAX_DBC_BYTES + 1)
            if len(raw) > MAX_DBC_BYTES:
                raise ValueError(f"DBC 文件超过 4 MiB · {path.name}")
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("gb18030")
            database = cantools.database.load_string(text, database_format="dbc", strict=False)
            file = {"name": path.name, "sha256": sha256(raw).hexdigest()}
            self.files.append(file)
            for message in database.messages:
                key = message.frame_id, message.is_extended_frame, message.is_fd, message.length
                definitions[key].append((message, file))
        for key, candidates in definitions.items():
            message, _ = candidates[0]
            layout = _layout(message)
            if any(_layout(other) != layout for other, _ in candidates[1:]):
                if any(_fault_signals(candidate)[0] for candidate, _ in candidates):
                    self.conflicts.add(key)
                continue
            signals, rules = _fault_signals(message)
            if signals:
                decoder = Message(message.frame_id, message.name, message.length, signals,
                                  is_extended_frame=message.is_extended_frame, is_fd=message.is_fd)
                self.decoders[key] = decoder, rules, [file for _, file in candidates]

    def accept(self, frame):
        if frame.is_error_frame or frame.is_remote_frame or not frame.is_rx:
            return
        key = frame.arbitration_id, frame.is_extended_id, frame.is_fd, len(frame.data)
        if key in self.conflicts:
            self.ambiguous_frames += 1
            return
        binding = self.decoders.get(key)
        if binding is None or frame.dlc != len(frame.data):
            return
        decoder, rules, files = binding
        try:
            values = decoder.decode(frame.data, decode_choices=False, scaling=False)
        except (DecodeError, ValueError):
            self.decode_errors += 1
            return
        self.matched_frames += 1
        for name, value in values.items():
            description, active = rules[name]
            if value not in active:
                continue
            group_key = key, frame.channel, name, value
            group = self.groups.get(group_key)
            if group is None and len(self.groups) >= GROUP_LIMIT:
                self.omitted_reports += 1
                continue
            evidence = {"start_ns": str(frame.t_ns), "frame_sequences": [frame.sequence],
                        "payload_hex": frame.data.hex().upper()}
            if group is None:
                group = {
                    "signal": name, "description": description, "state": active[value], "value": value,
                    "message": decoder.name, "can_id": f"0x{frame.arbitration_id:X}", "channel": frame.channel,
                    "is_extended_id": frame.is_extended_id, "is_fd": frame.is_fd, "files": files,
                    "reports": 0, "first": evidence,
                }
                self.groups[group_key] = group
            group["reports"] += 1
            group["last"] = evidence

    def report(self):
        status = "UNAVAILABLE" if self.error else "READY" if self.files else "UNCONFIGURED"
        return {
            "status": status, "error": self.error, "files": self.files, "matched_frames": self.matched_frames,
            "ambiguous_frames": self.ambiguous_frames, "decode_errors": self.decode_errors,
            "omitted_reports": self.omitted_reports,
            "groups": sorted(self.groups.values(), key=lambda row: row["first"]["frame_sequences"][0]),
        }
