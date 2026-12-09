"""Passive decoder for classic J1939 diagnostic messages and broadcast transport."""

from collections import Counter
from dataclasses import dataclass, field

from .domain.frames import Frame

DM1 = 0xFECA
DM2 = 0xFECB
TP_CM = 0xEC00
TP_DT = 0xEB00
BAM = 0x20
RTS = 0x10
ABORT = 0xFF
GLOBAL = 0xFF
TIMEOUT_NS = 750_000_000
MAX_PENDING = 1024
ISSUE_PREVIEW = 64
LAMPS = ("protect", "amber", "stop", "mil")


def address(identifier):
    pgn = (identifier >> 8) & 0x3FFFF
    format_byte = (pgn >> 8) & 0xFF
    if format_byte < 240:
        return pgn & 0x3FF00, identifier & 0xFF, pgn & 0xFF
    return pgn, identifier & 0xFF, None


def _dtcs(payload):
    for offset in range(2, len(payload), 4):
        record = payload[offset:offset + 4]
        if record in (b"\0" * 4, b"\xff" * 4):
            continue
        low, high, flags, counter = record
        cm, occurrence = counter >> 7, counter & 0x7F
        yield {"spn": None if cm else low | high << 8 | (flags & 0xE0) << 11,
               "fmi": None if cm else flags & 0x1F,
               "occurrence": None if occurrence == 127 else occurrence,
               "conversion_method": cm, "raw_hex": record.hex()}


@dataclass(slots=True)
class Transfer:
    start: Frame
    size: int
    packets: int
    last_ns: int
    sequences: list[int]
    data: bytearray = field(default_factory=bytearray)


class Dm1Decoder:
    def __init__(self, pgn=DM1):
        self.pgn = pgn
        self.kind = "dm1" if pgn == DM1 else "dm2"
        self.counts = Counter()
        self.issue_counts = Counter()
        self.issues = []
        self._pending = {}
        self._deadline = None

    def _issue(self, reason, frame, seen=None, **details):
        self.issue_counts[reason] += 1
        if len(self.issues) < ISSUE_PREVIEW:
            _, source, destination = address(frame.arbitration_id)
            self.issues.append({
                "reason": reason, "channel": frame.channel, "source_address": source,
                "destination": destination, "start_sequence": frame.sequence,
                "observed_sequence": seen.sequence if seen is not None else None, **details,
            })

    def _expire(self, stamp):
        if self._deadline is None or stamp <= self._deadline:
            return
        self._deadline = None
        for key, transfer in tuple(self._pending.items()):
            deadline = transfer.last_ns + TIMEOUT_NS
            if stamp > deadline:
                self._issue("BAM_TIMEOUT", transfer.start, received_packets=len(transfer.sequences) - 1)
                del self._pending[key]
            elif self._deadline is None or deadline < self._deadline:
                self._deadline = deadline

    def finish(self):
        for transfer in self._pending.values():
            self._issue("BAM_EOF", transfer.start, received_packets=len(transfer.sequences) - 1)
        self._pending.clear()
        self._deadline = None

    def _message(self, start, end, payload, sequences, transport):
        lamp, flash = payload[:2]
        lamps = {kind: {"status": (lamp >> (i * 2)) & 3, "flash": (flash >> (i * 2)) & 3}
                 for i, kind in enumerate(LAMPS)}
        codes = list(_dtcs(payload))
        self.counts[f"{self.kind}_messages"] += 1
        if not codes:
            state = "NO_DTC" if transport == "SINGLE" and payload[2:6] == b"\0" * 4 else "UNAVAILABLE"
            category = "empty" if state == "NO_DTC" else "unavailable"
            self.counts[f"{category}_{self.kind}"] += 1
        else:
            state = "DTC"
            legacy = sum(code["conversion_method"] for code in codes)
            self.counts["legacy_dtcs"] += legacy
            self.counts["decoded_dtcs"] += len(codes) - legacy
        return {
            "channel": start.channel, "source_address": start.arbitration_id & 0xFF, "pgn": self.pgn,
            "priority": (start.arbitration_id >> 26) & 7, "destination": GLOBAL if transport == "BAM" else None,
            "first_can_id": f"0x{start.arbitration_id:08X}",
            "start_ns": str(start.t_ns), "end_ns": str(end.t_ns),
            "source_timestamp": start.source_timestamp, "frame_sequences": sequences, "transport": transport,
            "state": state, "lamps": lamps, "payload_hex": payload.hex(), "dtcs": codes,
        }

    def _announce(self, frame, key):
        data = frame.data
        if len(data) != 8 or frame.dlc != 8:
            transfer = self._pending.pop(key, None)
            if transfer is not None:
                self._issue("BAM_LENGTH", transfer.start, frame)
            elif len(data) >= 8 and int.from_bytes(data[5:8], "little") == self.pgn:
                self._issue("BAM_HEADER", frame)
            return
        control = data[0]
        if control not in (BAM, RTS, ABORT):
            return
        target = int.from_bytes(data[5:8], "little")
        transfer = self._pending.pop(key, None)
        if transfer is not None:
            self._issue("BAM_REPLACED" if control != ABORT else "BAM_ABORTED", transfer.start, frame)
        if target != self.pgn or control == ABORT:
            return
        if control == RTS:
            self._issue("UNSUPPORTED_TRANSPORT", frame)
            return
        size, packets = int.from_bytes(data[1:3], "little"), data[3]
        if key[0] is None or key[2] != GLOBAL or not (10 <= size <= 1785 and (size - 2) % 4 == 0):
            self._issue("BAM_HEADER", frame)
            return
        if packets != (size + 6) // 7:
            self._issue("BAM_HEADER", frame)
            return
        if len(self._pending) >= MAX_PENDING:
            self._issue("BAM_CAPACITY", frame)
            return
        self._pending[key] = Transfer(frame, size, packets, frame.t_ns, [frame.sequence])
        deadline = frame.t_ns + TIMEOUT_NS
        if self._deadline is None or deadline < self._deadline:
            self._deadline = deadline

    def _data(self, frame, key):
        transfer = self._pending.get(key)
        if transfer is None:
            return None
        if len(frame.data) != 8 or frame.dlc != 8:
            self._issue("BAM_LENGTH", transfer.start, frame)
            del self._pending[key]
            return None
        expected = len(transfer.sequences)
        if frame.data[0] != expected:
            self._issue("BAM_SEQUENCE", transfer.start, frame, expected_packet=expected, packet=frame.data[0])
            del self._pending[key]
            return None
        transfer.sequences.append(frame.sequence)
        transfer.data.extend(frame.data[1:])
        transfer.last_ns = frame.t_ns
        if expected == transfer.packets:
            del self._pending[key]
            self.counts["bam_completed"] += 1
            return self._message(transfer.start, frame, transfer.data[:transfer.size], transfer.sequences, "BAM")
        return None

    def accept(self, frame: Frame):
        self._expire(frame.t_ns)
        if not frame.is_extended_id or frame.is_error_frame or frame.is_remote_frame:
            return None
        pgn, source, destination = address(frame.arbitration_id)
        if pgn not in (self.pgn, TP_CM, TP_DT):
            return None
        if frame.is_fd:
            if pgn == self.pgn:
                self._issue("UNSUPPORTED_FD", frame)
            return None
        if pgn == self.pgn:
            if not 6 <= len(frame.data) <= 8 or frame.dlc != len(frame.data):
                self._issue(f"{self.kind.upper()}_LENGTH", frame)
                return None
            return self._message(frame, frame, frame.data[:6], [frame.sequence], "SINGLE")
        key = (frame.channel, source, destination)
        if pgn == TP_CM:
            self._announce(frame, key)
            return None
        return self._data(frame, key)
