"""Compare observed CAN intervals to an explicit expectation and time window."""

from collections import Counter
from hashlib import sha256
import json
import re

from . import __version__
from .capture import read_capture_quality
from .traffic import Intervals, checked_log, stream_key

NS_PER_MS = 1_000_000
MAX_POLICY_BYTES = 64 * 1024
MAX_CHECKS = 128


def require_fields(value, fields, context):
    if not isinstance(value, dict) or value.keys() != set(fields.split()):
        raise ValueError(f"{context}字段应为 {fields}")


def unique_json_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"周期配置含重复字段 {key}")
        obj[key] = value
    return obj


def require_text(value, label):
    if not isinstance(value, str) or not value.strip() or any(ord(char) < 32 for char in value):
        raise ValueError(f"{label}需为非空的单行文字")


def validate_check(rule, position):
    label = f"第 {position} 项"
    require_fields(rule, "name channel can_id extended fd direction period_ms max_gap_ms", label)
    require_text(rule["name"], f"{label}名称")
    if type(rule["channel"]) is not int or rule["channel"] < 0:
        raise ValueError(f"{label}通道需为非负整数")
    if type(rule["extended"]) is not bool or type(rule["fd"]) is not bool or rule["direction"] not in ("RX", "TX"):
        raise ValueError(f"{label}需明确标准或扩展帧、经典 CAN 或 FD，以及 RX 或 TX")
    identifier = rule["can_id"]
    if isinstance(identifier, str) and re.fullmatch(r"0[xX][\da-fA-F]{1,8}", identifier, re.ASCII):
        identifier = int(identifier, 16)
    id_max = 0x1FFFFFFF if rule["extended"] else 0x7FF
    if type(identifier) is not int or not 0 <= identifier <= id_max:
        raise ValueError(f"{label} CAN ID 超出帧格式范围，请填写整数或 0x 开头的十六进制")
    period, limit = rule["period_ms"], rule["max_gap_ms"]
    if type(period) is not int or type(limit) is not int or not 0 < period <= limit:
        raise ValueError(f"{label}周期及间隔上限应为正整数毫秒，且上限至少等于周期")
    return {**rule, "can_id": identifier}


def load_policy(path):
    with path.open("rb") as file:
        raw = file.read(MAX_POLICY_BYTES + 1)
    if len(raw) > MAX_POLICY_BYTES:
        raise ValueError("周期配置超过 64 KiB")
    try:
        policy = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_json_object)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("周期配置应为 UTF-8 JSON") from exc
    require_fields(policy, "schema_version name source demo window_ms checks", "周期配置")
    if policy["schema_version"] != "1.0" or type(policy["demo"]) is not bool:
        raise ValueError("周期配置需声明 schema_version 1.0 和布尔型 demo")
    require_text(policy["name"], "配置名称")
    require_text(policy["source"], "预期周期及工况来源")
    window = policy["window_ms"]
    require_fields(window, "start end", "应发送时间窗")
    start, end = window["start"], window["end"]
    if type(start) is not int or type(end) is not int or not 0 <= start < end:
        raise ValueError("时间窗需使用整数毫秒，且 0 ≤ start < end")
    rules = policy["checks"]
    if not isinstance(rules, list) or not 1 <= len(rules) <= MAX_CHECKS:
        raise ValueError(f"周期配置需含 1 至 {MAX_CHECKS} 项核验")
    checks = {}
    for position, rule in enumerate(rules, 1):
        item = validate_check(rule, position)
        key = (item["channel"], item["can_id"], item["extended"], item["fd"], item["direction"] == "RX")
        if key in checks:
            raise ValueError(f"第 {position} 项与前项使用相同报文分组")
        checks[key] = item
    metadata = {key: value for key, value in policy.items() if key != "checks"}
    metadata.update(file=path.name, source_sha256=sha256(raw).hexdigest())
    return metadata, checks


def interval_verdict(group, channel_frames, start, end, limit, coverage_issue):
    if coverage_issue is not None:
        return "UNKNOWN", coverage_issue
    if not channel_frames:
        return "UNKNOWN", "CHANNEL_NOT_OBSERVED"
    if group is None:
        return "UNKNOWN", "MESSAGE_NOT_OBSERVED"
    if group.frames == 1:
        return "UNKNOWN", "ONLY_ONE_FRAME"
    if group.first_time == group.last_time:
        return "UNKNOWN", "NO_DISTINCT_TIMESTAMPS"
    if group.maximum > limit:
        return "GAP_EXCEEDED", "INTERVAL_OVER_LIMIT"
    if group.first_time - start > limit or end - group.last_time > limit:
        return "UNKNOWN", "WINDOW_EDGES_UNVERIFIED"
    return "WITHIN_LIMIT", "WITHIN_LIMIT"


def inspect_timing(log, policy, *, cancelled=None):
    metadata, checks = load_policy(policy)
    start, end = (metadata["window_ms"][edge] * NS_PER_MS for edge in ("start", "end"))
    caps = {key: item["max_gap_ms"] * NS_PER_MS for key, item in checks.items()}
    channels = {key[0] for key in checks}
    groups, channel_frames, exceeding = {}, Counter(), Counter()
    log_end = None
    with checked_log(log, cancelled) as (source, digest):
        for frame in source.frames():
            log_end = frame.t_ns
            if (not start <= frame.t_ns <= end or frame.channel not in channels
                    or frame.is_error_frame or frame.is_remote_frame):
                continue
            channel_frames[frame.channel] += 1
            key = stream_key(frame)
            if key not in checks:
                continue
            group = groups.get(key)
            if group is None:
                groups[key] = Intervals(frame.t_ns, frame.t_ns, frame.sequence, frame.sequence)
            else:
                exceeding[key] += frame.t_ns - group.last_time > caps[key]
                group.add(frame)
    capture = read_capture_quality(log, digest)
    reader_quality = {key: count for key, count in source.stats.items() if key != "read"}
    coverage_issue = None
    if reader_quality:
        coverage_issue = "INVALID_TIMEBASE"
    elif capture is not None and capture["state"] != "COMPLETE":
        coverage_issue = "CAPTURE_INCOMPLETE"
    elif log_end is None or log_end < end:
        coverage_issue = "WINDOW_NOT_COVERED"
    results = []
    for key, rule in checks.items():
        group, observed = groups.get(key), channel_frames[rule["channel"]]
        state, reason = interval_verdict(group, observed, start, end, caps[key], coverage_issue)
        observation = group.summary() if group else {
            "frames": 0, "intervals": 0, "same_timestamp_intervals": 0,
            "first_frame": None, "last_frame": None, "first_time_ns": None, "last_time_ns": None,
            "min_interval_ns": None, "mean_interval_ns": None, "max_interval_ns": None, "max_interval_frames": [],
        }
        results.append({**rule, **observation, "channel_data_frames": observed,
                        "over_limit_intervals": exceeding[key], "state": state, "reason": reason})
    return {"schema_version": "1.0", "app_version": __version__, "analysis": "CAN_TIMING_CHECK",
            "source": log.name, "source_sha256": digest, "timestamp_kind": source.timestamp_kind,
            "policy": metadata, "scanned_frames": source.stats["read"], "log_end_ns": log_end,
            "reader_quality": reader_quality, "capture_quality": capture, "results": results}
