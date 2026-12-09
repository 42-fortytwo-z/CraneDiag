"""Passive UDS inspection for an explicit pair of classic CAN identifiers."""

from collections import Counter
from dataclasses import dataclass

from . import __version__
from .adapters.file import FileSource
from .capture import read_capture_quality
from .domain.frames import Frame, ReplayCancelled
from .profile import sha

READ_DTC = 0x19
READ_DID = 0x22
SUPPORTED = (READ_DTC, READ_DID)
DTC_SUBFUNCTIONS = (0x01, 0x02, 0x0A)
SEGMENT_NS = RESPONSE_NS = 1_000_000_000
PENDING_NS = 5_000_000_000
MAX_TRACKED = 1024
PREVIEW_LIMIT = 500


@dataclass(slots=True)
class Transfer:
    first: Frame
    size: int
    payload: bytearray
    sequences: list[int]
    next_packet: int
    deadline: int


@dataclass(slots=True)
class Request:
    first: Frame
    frames: list[int]
    service: int
    parameter: int
    suppress_positive: bool
    deadline: int


class UdsDecoder:
    def __init__(self, request_id, response_id, extended, limit):
        self.request_id, self.response_id = request_id, response_id
        self.extended, self.limit = extended, limit
        self.messages = []
        self.counts = Counter()
        self.flow_control_frames = 0
        self.transfers = {}
        self.requests = {}
        self.deadline = None

    def _emit(self, state, first, frames=None, end=None, service=None, request=None, **extra):
        self.counts[state] += 1
        if len(self.messages) < self.limit:
            self.messages.append({
                "state": state, "channel": first.channel, "can_id": first.arbitration_id,
                "direction": "REQUEST" if first.arbitration_id == self.request_id else "RESPONSE",
                "start_ns": str(first.t_ns), "end_ns": str((end or first).t_ns),
                "frame_sequences": frames if frames is not None else [first.sequence],
                "request_frames": request.frames if request else [],
                "service": service, **extra,
            })

    def _schedule(self, deadline):
        if self.deadline is None or deadline < self.deadline:
            self.deadline = deadline

    def _expire(self, now):
        if now is not None and (self.deadline is None or now <= self.deadline):
            return
        self.deadline = None
        for key, item in tuple(self.transfers.items()):
            if now is None or now > item.deadline:
                self._emit("ISOTP_EOF" if now is None else "ISOTP_TIMEOUT", item.first, item.sequences)
                del self.transfers[key]
            else:
                self._schedule(item.deadline)
        for channel, item in tuple(self.requests.items()):
            if now is None or now > item.deadline:
                if not item.suppress_positive:
                    self._emit("REQUEST_EOF" if now is None else "REQUEST_TIMEOUT",
                               item.first, item.frames, service=item.service)
                del self.requests[channel]
            else:
                self._schedule(item.deadline)

    def _request(self, payload, first, frames, end):
        previous = self.requests.pop(first.channel, None)
        if previous is not None and not previous.suppress_positive:
            self._emit("REQUEST_REPLACED", previous.first, previous.frames, service=previous.service)
        sid = payload[0]
        if sid == READ_DTC and len(payload) >= 2:
            parameter = payload[1] & 0x7F
            suppress = bool(payload[1] & 0x80)
            supported = parameter in DTC_SUBFUNCTIONS and len(payload) == (2 if parameter == 0x0A else 3)
        elif sid == READ_DID:
            parameter, suppress = int.from_bytes(payload[1:3], "big"), False
            supported = len(payload) == 3
        else:
            supported = False
        if not supported:
            self._emit("UNSUPPORTED_REQUEST", first, frames, end, sid)
            return
        if len(self.requests) >= MAX_TRACKED:
            self._emit("REQUEST_CAPACITY", first, frames, end, sid)
            return
        deadline = end.t_ns + RESPONSE_NS
        self.requests[first.channel] = Request(first, frames, sid, parameter, suppress, deadline)
        self._schedule(deadline)
        self._emit("REQUEST", first, frames, end, sid, payload_hex=payload.hex(),
                   parameter=parameter, suppress_positive_response=suppress)

    @staticmethod
    def _matches(request, payload):
        if request is None or payload[0] != request.service + 0x40:
            return False
        if request.service == READ_DTC:
            return len(payload) >= 2 and payload[1] == request.parameter
        return len(payload) >= 3 and int.from_bytes(payload[1:3], "big") == request.parameter

    @staticmethod
    def _details(service, payload):
        if service == READ_DID and len(payload) >= 4:
            return {"did": int.from_bytes(payload[1:3], "big"), "data_hex": payload[3:].hex()}
        if service != READ_DTC or len(payload) < 3:
            return None
        subfunction, availability = payload[1:3]
        if subfunction == 0x01 and len(payload) == 6:
            return {"subfunction": subfunction, "status_availability": availability,
                    "dtc_format": payload[3], "dtc_count": int.from_bytes(payload[4:6], "big")}
        if subfunction in (0x02, 0x0A) and (len(payload) - 3) % 4 == 0:
            return {"subfunction": subfunction, "status_availability": availability,
                    "dtcs": [{"dtc": payload[i:i + 3].hex().upper(), "status": payload[i + 3]}
                             for i in range(3, len(payload), 4)]}
        return None

    def _response(self, payload, first, frames, end):
        request = self.requests.get(first.channel)
        if payload[0] == 0x7F and len(payload) < 2:
            self._emit("MALFORMED_RESPONSE", first, frames, end, payload_hex=payload.hex())
            return
        service = payload[1] if payload[0] == 0x7F and len(payload) >= 2 else payload[0] - 0x40
        if service not in SUPPORTED:
            self._emit("UNSUPPORTED_RESPONSE", first, frames, end, response_sid=payload[0])
            return
        evidence = {"payload_hex": payload.hex()}
        if payload[0] == 0x7F:
            if len(payload) != 3:
                state = "MALFORMED_RESPONSE"
            elif request is None or request.service != service:
                state = "UNMATCHED_RESPONSE"
                evidence["details"] = {"nrc": payload[2]}
            else:
                nrc = payload[2]
                evidence["details"] = {"nrc": nrc}
                if nrc == 0x78:
                    state = "RESPONSE_PENDING"
                    request.deadline = end.t_ns + PENDING_NS
                    self._schedule(request.deadline)
                else:
                    state = "NEGATIVE_RESPONSE"
                    del self.requests[first.channel]
                self._emit(state, first, frames, end, service, request, **evidence)
                return
        elif not self._matches(request, payload):
            state = "UNMATCHED_RESPONSE"
        else:
            details = self._details(service, payload)
            if details is not None:
                del self.requests[first.channel]
                self._emit("POSITIVE_RESPONSE", first, frames, end, service, request,
                           details=details, **evidence)
                return
            state = "MALFORMED_RESPONSE"
        self._emit(state, first, frames, end, service, **evidence)

    def _message(self, payload, first, frames, end):
        if first.arbitration_id == self.request_id:
            self._request(payload, first, frames, end)
        else:
            self._response(payload, first, frames, end)

    def _extend_response(self, transfer):
        if transfer.first.arbitration_id == self.response_id:
            request = self.requests.get(transfer.first.channel)
            if self._matches(request, transfer.payload):
                request.deadline = max(request.deadline, transfer.deadline)
                self._schedule(request.deadline)

    def _first(self, frame, key):
        raw = frame.data
        size = ((raw[0] & 0x0F) << 8 | raw[1]) if len(raw) >= 2 else 0
        if len(raw) != 8 or size < 8 or frame.channel is None:
            self._emit("ISOTP_LENGTH", frame)
        elif len(self.transfers) >= MAX_TRACKED:
            self._emit("ISOTP_CAPACITY", frame)
        else:
            transfer = Transfer(frame, size, bytearray(raw[2:]), [frame.sequence], 1, frame.t_ns + SEGMENT_NS)
            self.transfers[key] = transfer
            self._schedule(transfer.deadline)
            self._extend_response(transfer)

    def _consecutive(self, frame, key):
        transfer = self.transfers.get(key)
        if transfer is None:
            self._emit("ISOTP_ORPHAN", frame)
            return
        raw = frame.data
        if raw[0] & 0x0F != transfer.next_packet:
            self._emit("ISOTP_SEQUENCE", transfer.first, [*transfer.sequences, frame.sequence], frame,
                       expected_packet=transfer.next_packet, packet=raw[0] & 0x0F)
            del self.transfers[key]
            return
        needed = min(7, transfer.size - len(transfer.payload))
        if len(raw) - 1 < needed:
            self._emit("ISOTP_LENGTH", transfer.first, [*transfer.sequences, frame.sequence], frame)
            del self.transfers[key]
            return
        transfer.payload.extend(raw[1:1 + needed])
        transfer.sequences.append(frame.sequence)
        if len(transfer.payload) == transfer.size:
            del self.transfers[key]
            self._message(transfer.payload, transfer.first, transfer.sequences, frame)
        else:
            transfer.next_packet = (transfer.next_packet + 1) & 0x0F
            transfer.deadline = frame.t_ns + SEGMENT_NS
            self._schedule(transfer.deadline)
            self._extend_response(transfer)

    def accept(self, frame):
        self._expire(frame.t_ns)
        if (frame.arbitration_id not in (self.request_id, self.response_id)
                or frame.is_extended_id != self.extended or frame.is_error_frame or frame.is_remote_frame):
            return
        if frame.is_fd:
            self._emit("UNSUPPORTED_FD", frame)
            return
        raw = frame.data
        key = (frame.channel, frame.arbitration_id)
        if not 1 <= len(raw) <= 8 or frame.dlc != len(raw):
            old = self.transfers.pop(key, None)
            if old is None:
                self._emit("ISOTP_LENGTH", frame)
            else:
                self._emit("ISOTP_LENGTH", old.first, [*old.sequences, frame.sequence], frame)
            return
        kind = raw[0] >> 4
        if kind in (0, 1):
            old = self.transfers.pop(key, None)
            if old is not None:
                self._emit("ISOTP_REPLACED", old.first, old.sequences, frame)
        if kind == 0:
            length = raw[0] & 0x0F
            if 1 <= length <= len(raw) - 1 and frame.channel is not None:
                self._message(raw[1:1 + length], frame, [frame.sequence], frame)
            else:
                self._emit("ISOTP_LENGTH", frame)
        elif kind == 1:
            self._first(frame, key)
        elif kind == 2:
            self._consecutive(frame, key)
        elif kind == 3:
            if len(raw) >= 3:
                self.flow_control_frames += 1
            else:
                self._emit("ISOTP_LENGTH", frame)
        else:
            self._emit("UNSUPPORTED_PCI", frame)

    def finish(self):
        self._expire(None)


def inspect_uds(log, request_id, response_id, *, extended=False, limit=PREVIEW_LIMIT, cancelled=None):
    maximum = 0x1FFFFFFF if extended else 0x7FF
    if any(type(value) is not int or not 0 <= value <= maximum for value in (request_id, response_id)):
        raise ValueError("CAN ID 超出所选帧格式的范围")
    if request_id == response_id:
        raise ValueError("请求和响应 CAN ID 必须不同")
    if type(limit) is not int or not 1 <= limit <= PREVIEW_LIMIT:
        raise ValueError(f"预览上限应在 1 至 {PREVIEW_LIMIT} 之间")

    def guard():
        if cancelled is not None and cancelled():
            raise ReplayCancelled()

    guard()
    source = FileSource(log, guard)
    source.validate()
    digest = sha(log)
    guard()
    decoder = UdsDecoder(request_id, response_id, extended, limit)
    for frame in source.frames():
        decoder.accept(frame)
    guard()
    decoder.finish()
    stats = {
        "scanned_frames": source.stats["read"], "flow_control_frames": decoder.flow_control_frames,
        "states": dict(decoder.counts), "message_preview_omitted": decoder.counts.total() - len(decoder.messages),
        "reader_quality": {key: value for key, value in source.stats.items() if key != "read"},
    }
    capture = read_capture_quality(log, digest)
    if capture is not None:
        stats["capture_quality"] = capture
    return {"schema_version": "1.0", "app_version": __version__, "protocol": "UDS",
            "source": log.name, "source_sha256": digest,
            "addressing": {"format": "normal", "request_id": request_id, "response_id": response_id,
                           "extended_can_id": extended},
            "observation_windows_ms": {"response": RESPONSE_NS // 1_000_000,
                                       "pending": PENDING_NS // 1_000_000, "segment": SEGMENT_NS // 1_000_000},
            "stats": stats, "messages": decoder.messages}

