import copy
import json
from pathlib import Path

import pytest

from cranediag.contracts import ContractError, from_wire, to_wire
from cranediag.profile import load
from cranediag.replay import replay

ROOT = Path(__file__).resolve().parents[1]

@pytest.fixture
def report():
    return replay(ROOT / "examples/traces/abnormal.blf", load(ROOT / "profiles/demo"))

def test_time_encoding_and_ids(report):
    report["session"]["elapsed_ns"] = 9_007_199_254_740_999
    wire = to_wire(report)
    assert wire["schema_version"] == "1.0"
    assert wire["session"]["elapsed_ns"] == "9007199254740999"
    assert wire["session"]["clock"]["precision_ns"] is None
    assert wire == to_wire(copy.deepcopy(report))
    evidence = wire["finding"]["evidence"]
    assert all(e["session_id"] == wire["session"]["session_id"] for e in evidence)
    assert all(e["finding_id"] == wire["finding"]["finding_id"] for e in evidence)
    assert len({e["evidence_id"] for e in evidence}) == len(evidence)
    assert from_wire(json.loads(json.dumps(wire))) == wire

def test_future_minor_fields_are_preserved(report):
    wire = to_wire(report)
    wire["schema_version"] = "1.3"
    wire["optional_future"] = {"value": 1}
    assert from_wire(wire) == wire

@pytest.mark.parametrize("defect", ["major", "evidence_link", "duplicate", "numeric_ns", "unsafe_name"])
def test_import_rejects_incompatible_or_corrupt_contract(report, defect):
    wire = to_wire(report)
    if defect == "major":
        wire["schema_version"] = "2.0"
    if defect == "evidence_link":
        wire["finding"]["evidence"][0]["finding_id"] = "finding_" + "f" * 64
    if defect == "duplicate":
        wire["finding"]["evidence"].append(wire["finding"]["evidence"][0])
    if defect == "numeric_ns":
        wire["session"]["elapsed_ns"] = 9007199254740999
    if defect == "unsafe_name":
        wire["session"]["source"] = "C:/private/trace.blf"
    with pytest.raises(ContractError):
        from_wire(wire)

def test_unknown_remains_unknown():
    raw = replay(ROOT / "examples/traces/abnormal.blf", load(ROOT / "profiles/demo"),
                 version="not-demo")
    wire = from_wire(to_wire(raw))
    assert wire["finding"]["state"] == "UNKNOWN"
    assert wire["finding"]["reason"] == "VERSION_MISMATCH"
    assert wire["finding"]["event_t_ns"] is None
    assert wire["demo"] is True
