"""Strict, bounded local DEMO profile loader; no executable expressions."""
import hashlib
import math
from pathlib import Path

import cantools
import yaml

from pydantic import BaseModel, ConfigDict
from typing import Literal

from .domain.rules import OPS


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_min_length=1)
    schema_version: Literal[1]
    profile_id: Literal["DEMO"]
    profile_version: str
    vehicle_target: str
    software_version: str
    status: Literal["demo"]


def sha(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def keys(obj, fields):
    if not isinstance(obj, dict) or set(obj) != set(fields.split()):
        raise ValueError(f"字段不匹配，应为 {fields}")
    return obj


class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        pairs = self.construct_pairs(node, deep=deep)
        if len(dict(pairs)) != len(pairs):
            raise ValueError("YAML 不允许重复键")
        return dict(pairs)


def load(root, *, rule_set=None):
    hashes = {}

    def path(name, limit):
        p = (root / name).resolve(strict=True)
        if not p.is_relative_to(root) or p.stat().st_size > limit:
            raise ValueError(f"配置文件超出目录或大小限制：{name}")
        hashes[p.relative_to(root).as_posix()] = sha(p)
        return p

    def doc(name):
        with path(name, 65536).open(encoding="utf-8") as f:
            return yaml.load(f, Loader=UniqueLoader)

    root = Path(root).resolve(strict=True)
    m = Manifest.model_validate(doc("manifest.yaml")).model_dump()
    channels, messages, names = {}, {}, {}
    for raw, entry in doc("channels.yaml").items():
        bus_data = keys(entry, "bus dbc")
        bus, filename = bus_data["bus"], bus_data["dbc"]
        if not isinstance(raw, str) or not raw.isascii() or not raw.isdecimal() or str(int(raw)) != raw:
            raise ValueError("通道应为从 0 开始的字符串索引")
        if not isinstance(bus, str) or not bus or bus in channels.values():
            raise ValueError("总线名称为空或重复")
        if not isinstance(filename, str) or Path(filename).name != filename or not filename.endswith(".dbc"):
            raise ValueError("仅接受配置目录内的 DBC 文件名")
        channels[int(raw)] = bus
        db = cantools.database.load_file(path(filename, 10 * 1024**2), strict=True)
        for msg in db.messages:
            addr = (bus, msg.is_extended_frame, msg.frame_id)
            if addr in messages or (bus, msg.name) in names:
                raise ValueError("DBC 报文 ID 或名称重复")
            messages[addr] = names[(bus, msg.name)] = msg
    if not channels:
        raise ValueError("至少需要一路总线")
    aliases = doc("signals.yaml")
    for alias, spec in aliases.items():
        keys(spec, "bus frame signal max_age_ms unit")
        msg = names.get((spec["bus"], spec["frame"]))
        if msg is None or not any(s.name == spec["signal"] and s.unit == spec["unit"] for s in msg.signals):
            raise ValueError(f"信号未绑定或单位不一致：{alias}")
        if type(spec["max_age_ms"]) is not int or spec["max_age_ms"] <= 0:
            raise ValueError("有效期必须为正整数")
    def predicate(node, depth=0):
        if depth > 8 or not isinstance(node, dict):
            raise ValueError("规则嵌套过深或不是字典")
        if set(node) in ({"all"}, {"any"}):
            children = next(iter(node.values()))
            if not isinstance(children, list) or not 1 <= len(children) <= 20:
                raise ValueError("逻辑列表为空或过长")
            for child in children:
                predicate(child, depth + 1)
        elif set(node) == {"not"}:
            predicate(node["not"], depth + 1)
        else:
            keys(node, "signal op value")
            if (node["signal"] not in aliases or node["op"] not in OPS
                    or type(node["value"]) not in (int, float) or not math.isfinite(node["value"])):
                raise ValueError("非法信号、运算符或比较常量")

    def name_in_rules(name):
        if not isinstance(name, str) or Path(name).name != name or not name.endswith(".yaml"):
            raise ValueError("仅接受 rules 目录内的 YAML 文件名")
        candidate = (root / "rules" / name).resolve(strict=True)
        if candidate.parent != root / "rules":
            raise ValueError("规则文件必须在配置的 rules 目录内")
        return f"rules/{name}"

    if rule_set is None and (root / "rules/index.yaml").exists():
        rule_set = "index.yaml"
    rule_files = ["rex.yaml"] if rule_set is None else keys(doc(name_in_rules(rule_set)), "rules")["rules"]
    if not isinstance(rule_files, list) or not 1 <= len(rule_files) <= 32:
        raise ValueError("规则集应列出 1 至 32 个规则文件")
    rules, rule_ids = [], set()
    for filename in rule_files:
        rule = keys(doc(name_in_rules(filename)), "id version name duration_ms trigger candidate")
        if type(rule["duration_ms"]) is not int or rule["duration_ms"] <= 0:
            raise ValueError("持续时间必须为正整数")
        if (type(rule["version"]) is not int or rule["version"] <= 0
                or not isinstance(rule["id"], str) or not rule["id"].strip()
                or not isinstance(rule["name"], str) or not rule["name"].strip()):
            raise ValueError("规则 ID、名称或版本无效")
        if rule["id"] in rule_ids:
            raise ValueError(f'规则 ID 重复：{rule["id"]}')
        rule_ids.add(rule["id"])
        predicate(rule["trigger"])
        c = keys(rule["candidate"], "name before after")
        if not isinstance(c["name"], str) or not c["name"].strip():
            raise ValueError("候选原因名称不能为空")
        for cond in (c["before"], c["after"]):
            keys(cond, "signal op value")
            predicate(cond)
        rules.append(rule)
    return m, channels, messages, aliases, tuple(rules), hashes
