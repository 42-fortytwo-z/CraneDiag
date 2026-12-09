"""Wire contract: local, versioned and independent of GUI or CAN backends."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
from math import isfinite
import json

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from . import __version__


class ContractError(ValueError):
    pass


@lru_cache
def validator():
    root = files("cranediag").joinpath("schemas")
    documents = [json.loads(root.joinpath(f"{name}.schema.json").read_text(encoding="utf-8"))
                 for name in ("session", "evidence", "finding", "report")]
    for doc in documents:
        Draft202012Validator.check_schema(doc)
    registry = Registry().with_resources((doc["$id"], Resource.from_contents(doc)) for doc in documents)
    return Draft202012Validator(documents[-1], registry=registry)


def identity(kind, *components):
    raw = json.dumps(components, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                     allow_nan=False).encode()
    return f"{kind}_{sha256(raw).hexdigest()}"


def encode_finding(raw, sid, session):
    finding = deepcopy(raw)
    fid = identity("finding", sid, finding["id"], finding["rule_version"],
                   session["profile_file_sha256"], session["software_version_supplied"],
                   finding["event_t_ns"])
    finding.update(session_id=sid, finding_id=fid)
    if finding["event_t_ns"] is not None:
        finding["event_t_ns"] = str(finding["event_t_ns"])
    for e in finding["evidence"]:
        e.update(session_id=sid, finding_id=fid, quality="valid",
                 evidence_id=identity("evidence", fid, e["frame_seq"], e["alias"]))
        e["t_ns"] = str(e["t_ns"])
    return finding


def to_wire(report):
    data = deepcopy(report)
    session = data["session"]
    sid = identity("session", session["source_sha256"], session["channel_map"], session["timestamp_kind"])
    session.update(session_id=sid, case_id=None,
                   clock={"source_kind": "elapsed" if session["timestamp_kind"] == "relative" else "absolute_source",
                          "source_value": "parser_decimal_seconds", "relative_unit": "ns",
                          "precision_ns": None})
    session["channel_map"] = {str(k): v for k, v in session["channel_map"].items()}
    session["elapsed_ns"] = str(session["elapsed_ns"])
    if "findings" in report:
        findings = [encode_finding(f, sid, session) for f in report["findings"]]
        if not findings or report["findings"][0] != report["finding"]:
            raise ContractError("首条规则结论与主结论不匹配")
        data["findings"] = findings
        data["finding"] = findings[0]
        ids = [(f["finding_id"], f["state"], f["cause_state"]) for f in findings]
        report_id, version = identity("report", sid, ids, __version__), "1.1"
    else:
        f = data["finding"] = encode_finding(report["finding"], sid, session)
        report_id = identity("report", sid, f["finding_id"], __version__, f["state"], f["cause_state"])
        version = "1.0"
    data.update(schema_version=version, app_version=__version__, report_id=report_id)
    return from_wire(data)


def from_wire(data):
    version = data.get("schema_version") if isinstance(data, dict) else None
    if not isinstance(version, str) or version.split(".", 1)[0] != "1":
        raise ContractError(f"不支持的报告契约：{version!r}（需要 1.x）")
    err = next(validator().iter_errors(data), None)
    if err:
        location = ".".join(map(str, err.absolute_path)) or "(root)"
        raise ContractError(f"报告字段不符合契约：{location}（{err.validator}）")
    session, primary = data["session"], data["finding"]
    findings = data.get("findings", [primary])
    if findings[0] != primary:
        raise ContractError("首条规则结论与主结论不匹配")
    if len({f["id"] for f in findings}) != len(findings):
        raise ContractError("报告中的规则 ID 重复")
    for finding in findings:
        validate_finding(finding, session)
    return data


def validate_finding(finding, session):
    if session["session_id"] != finding["session_id"]:
        raise ContractError("诊断结论关联的会话不匹配")
    elapsed = int(session["elapsed_ns"])
    if finding["event_t_ns"] is not None and int(finding["event_t_ns"]) > elapsed:
        raise ContractError("事件时间超出会话")
    ids = set()
    for row in finding["evidence"]:
        if row["session_id"] != session["session_id"] or row["finding_id"] != finding["finding_id"]:
            raise ContractError("证据关联的会话或结论不匹配")
        if row["evidence_id"] in ids:
            raise ContractError("证据 ID 重复")
        if int(row["t_ns"]) > elapsed or not isfinite(row["value"]) or not isfinite(row["raw_value"]):
            raise ContractError("证据数值或时间无效")
        ids.add(row["evidence_id"])
