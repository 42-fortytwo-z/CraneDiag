"""Decode a local log once and evaluate each configured temporal rule."""

from collections import Counter
from itertools import groupby

from .adapters.dbc import DbcDecoder
from .capture import read_capture_quality
from .domain.frames import ReplayCancelled as ReplayCancelled
from .domain.rules import evaluate as evaluate
from .domain.temporal import MS, TemporalRule
from .traffic import checked_log


def replay(log, config, version=None, *, on_frame=None, on_sample=None, cancelled=None):
    manifest, channels, messages, aliases, rules, hashes = config
    checks = [TemporalRule(rule) for rule in rules]
    decoder = DbcDecoder(messages)
    counters, buses = Counter(), Counter()
    latest = {}
    by_message = {}
    for alias, spec in aliases.items():
        by_message.setdefault((spec["bus"], spec["frame"]), []).append((alias, spec))
    trace_end = 0
    seen_any = False
    with checked_log(log, cancelled) as (source, source_hash):
        for t, frames in groupby(source.frames(), key=lambda x: x.t_ns):
            seen_any = True
            trace_end = t

            def fresh(alias, time=t):
                row = latest.get(alias)
                return row if row is not None and 0 <= time - row["t_ns"] <= aliases[alias]["max_age_ms"] * MS else None

            for check in checks:
                check.before_frames(fresh)
            for f in frames:
                seq, ts = f.sequence, f.source_timestamp
                bus = channels.get(f.channel)
                if on_frame is not None:
                    on_frame(t, seq, f, bus)
                if bus is None:
                    counters["unmapped_channel"] += 1
                    continue
                quality, msg, values, raw = decoder.decode(bus, f)
                if quality != "valid":
                    counters[quality] += 1
                    continue
                buses[bus] += 1
                counters["decoded_extended"] += int(f.is_extended_id)
                signal_limits = {s.name: (s.minimum, s.maximum) for s in msg.signals}
                for alias, spec in by_message.get((bus, msg.name), ()):
                    name = spec["signal"]
                    if name not in values:  # Inactive multiplexed signal.
                        latest.pop(alias, None)
                        continue
                    value = values[name]
                    low, high = signal_limits[name]
                    if (low is not None and value < low) or (high is not None and value > high):
                        counters["invalid_signal"] += 1
                        latest.pop(alias, None)
                        continue
                    latest[alias] = {"frame_seq": seq, "t_ns": t, "source_timestamp": ts,
                                     "channel": f.channel, "bus": bus, "frame": msg.name,
                                     "signal": name, "alias": alias, "value": value,
                                     "raw_value": raw[name], "unit": spec["unit"],
                                     "can_id": f.arbitration_id, "extended": f.is_extended_id,
                                     "data_hex": f.data.hex()}
                    if on_sample is not None:
                        on_sample(latest[alias])
            for check in checks:
                check.after_frames(t, fresh)

    capture_quality = read_capture_quality(log, source_hash)
    counters.update(source.stats)
    blocked_reason = None
    if version is not None and version != manifest["software_version"]:
        blocked_reason = "VERSION_MISMATCH"
    elif capture_quality is not None and capture_quality["state"] != "COMPLETE":
        blocked_reason = "CAPTURE_INCOMPLETE"
    elif counters["out_of_order"] or counters["invalid_timestamp"]:
        blocked_reason = "TIMEBASE_INVALID"
    findings = [check.finish(blocked_reason, seen_any) for check in checks]
    stats = {**counters, "decoded_by_bus": dict(buses)}
    if capture_quality is not None:
        stats["capture_quality"] = capture_quality
    result = {"report_schema": 1, "demo": True,
              "session": {"source": log.name, "source_sha256": source_hash,
                          "profile": manifest, "profile_file_sha256": hashes,
                          "software_version_supplied": version, "channel_map": channels,
                          "timestamp_kind": source.timestamp_kind,
                          "first_source_timestamp": str(source.start) if source.start is not None else None,
                          "elapsed_ns": trace_end},
              "stats": stats, "finding": findings[0]}
    if len(findings) > 1:
        result["findings"] = findings
    return result
