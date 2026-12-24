"""Read a local CAN log and return J1939 DM1 or DM2 evidence without a DBC."""

from . import __version__
from .capture import read_capture_quality
from .dbc_faults import DbcFaultObserver
from .j1939 import DM1, DM2, Dm1Decoder
from .traffic import checked_log

PREVIEW_LIMIT = 500
SUMMARY_GROUP_LIMIT = 2000


def inspect_dm1(log, *, limit=PREVIEW_LIMIT, cancelled=None):
    return _inspect(log, (DM1,), limit, cancelled)[0]


def inspect_dm2(log, *, limit=PREVIEW_LIMIT, cancelled=None):
    return _inspect(log, (DM2,), limit, cancelled)[0]


def inspect_faults(log, *, limit=PREVIEW_LIMIT, cancelled=None, dbc_files=(), preview=None, on_frame=None):
    dbc = DbcFaultObserver(dbc_files)
    current, history = _inspect(log, (DM1, DM2), limit, cancelled, dbc=dbc, preview=preview, on_frame=on_frame)
    shared = {"scanned_frames", "reader_quality", "capture_quality", "timebase"}
    return {
        "schema_version": "1.0", "app_version": __version__, "protocol": "J1939_AUTO",
        "source": current["source"], "source_sha256": current["source_sha256"],
        "stats": {key: value for key, value in current["stats"].items() if key in shared},
        "reports": {"DM1": current, "DM2": history},
        "dbc_faults": dbc.report(),
    }


def _add_summary(groups, observation):
    pairs = dict.fromkeys(
        (code["spn"], code["fmi"]) for code in observation["dtcs"] if not code["conversion_method"]
    )
    if not pairs:
        return 0
    channel, address = observation["channel"], observation["source_address"]
    evidence = {name: observation[name] for name in ("start_ns", "end_ns", "frame_sequences", "transport")}
    start_frame = evidence["frame_sequences"][0]
    omitted = 0
    for spn, fmi in pairs:
        key = channel, address, spn, fmi
        group = groups.get(key)
        if group is None:
            if len(groups) >= SUMMARY_GROUP_LIMIT:
                omitted += 1
            else:
                groups[key] = {
                    "channel": channel, "source_address": address, "spn": spn, "fmi": fmi,
                    "reports": 1, "first": evidence, "last": evidence,
                }
            continue
        group["reports"] += 1
        # A BAM starting before a single frame can complete after it.
        if start_frame < group["first"]["frame_sequences"][0]:
            group["first"] = evidence
        if start_frame > group["last"]["frame_sequences"][0]:
            group["last"] = evidence
    return omitted


class _Inspection:
    def __init__(self, pgn, limit):
        self.decoder = Dm1Decoder(pgn)
        self.limit = limit
        self.messages = []
        self.groups = {}
        self.omitted_messages = 0
        self.omitted_reports = 0

    def accept(self, frame):
        observation = self.decoder.accept(frame)
        if observation is None or observation["state"] == "NO_DTC":
            return
        self.omitted_reports += _add_summary(self.groups, observation)
        if len(self.messages) < self.limit:
            self.messages.append(observation)
        else:
            self.omitted_messages += 1

    def report(self, log, source_hash, shared_stats):
        name = self.decoder.kind
        stats = {key: self.decoder.counts[key] for key in (
            f"{name}_messages", f"empty_{name}", f"unavailable_{name}", "decoded_dtcs",
            "legacy_dtcs", "bam_completed",
        )}
        stats.update(shared_stats, message_preview_omitted=self.omitted_messages,
                     issues=dict(self.decoder.issue_counts),
                     issue_preview_omitted=self.decoder.issue_counts.total() - len(self.decoder.issues))
        summary = {
            "group_limit": SUMMARY_GROUP_LIMIT, "omitted_reports": self.omitted_reports,
            "groups": sorted(self.groups.values(),
                             key=lambda row: (-row["reports"], row["first"]["frame_sequences"][0])),
        }
        return {"schema_version": "1.0", "app_version": __version__, "protocol": f"J1939_{name.upper()}",
                "source": log.name, "source_sha256": source_hash, "stats": stats,
                "messages": self.messages, "issues": self.decoder.issues, "dtc_summary": summary}


def _inspect(log, pgns, limit, cancelled, *, dbc=None, preview=None, on_frame=None):
    if type(limit) is not int or not 1 <= limit <= PREVIEW_LIMIT:
        raise ValueError(f"预览上限应在 1 至 {PREVIEW_LIMIT} 之间")

    inspections = [_Inspection(pgn, limit) for pgn in pgns]
    with checked_log(log, cancelled) as (source, source_hash):
        for frame in source.frames():
            if preview is not None and len(preview) < limit:
                preview.append(frame)
            for inspection in inspections:
                inspection.accept(frame)
            if dbc is not None:
                dbc.accept(frame)
            if on_frame is not None:
                on_frame(frame)
        for inspection in inspections:
            inspection.decoder.finish()
    stats = {"scanned_frames": source.stats["read"],
             "reader_quality": {key: value for key, value in source.stats.items() if key != "read"}}
    if on_frame is not None:
        stats["timebase"] = {"source": source.time_source,
                             "origin_ns": str(source.first_wall_ns) if source.first_wall_ns is not None else None}
    capture_quality = read_capture_quality(log, source_hash)
    if capture_quality is not None:
        stats["capture_quality"] = capture_quality
    return [inspection.report(log, source_hash, stats) for inspection in inspections]
