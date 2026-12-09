"""Per-bus and frame-format DBC decode using cantools."""
from cantools.database.errors import DecodeError


class DbcDecoder:
    def __init__(self, messages):
        self.messages = messages

    def decode(self, bus, frame):
        if frame.is_error_frame or frame.is_remote_frame:
            return "non_data", None, {}, {}
        msg = self.messages.get((bus, frame.is_extended_id, frame.arbitration_id))
        if msg is None:
            return "unknown_id", None, {}, {}
        if len(frame.data) != msg.length:
            return "length_mismatch", msg, {}, {}
        try:
            values = msg.decode(frame.data, decode_choices=False)
            raw = msg.decode(frame.data, decode_choices=False, scaling=False)
        except (DecodeError, ValueError, TypeError):
            return "decode_error", msg, {}, {}
        return "valid", msg, values, raw
