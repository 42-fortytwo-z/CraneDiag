import copy
import json
from pathlib import Path
import shutil

import pytest

from cranediag.contracts import ContractError, from_wire, to_wire
from cranediag.profile import load
from cranediag.replay import replay
from test_cli import call

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "examples/traces/abnormal.blf"


def test_rule_suite_scans_once_and_preserves_legacy_primary_finding():
    config = ROOT / "profiles/demo"
    inspected = []
    single = replay(LOG, load(config))
    multi = replay(LOG, load(config, rule_set="demo-suite.yaml"),
                   on_frame=lambda _, number, *_more: inspected.append(number))
    assert inspected == list(range(1, 42))
    assert multi["finding"] == single["finding"] == multi["findings"][0]
    assert [finding["state"] for finding in multi["findings"]] == ["TRIGGERED", "NOT_TRIGGERED"]
    assert "rules/demo-suite.yaml" in multi["session"]["profile_file_sha256"]
    wire = to_wire(multi)
    assert wire["schema_version"] == "1.1" and from_wire(wire) == wire
    assert wire["finding"] == wire["findings"][0]
    assert wire["findings"][0]["finding_id"] != wire["findings"][1]["finding_id"]
    assert to_wire(single)["schema_version"] == "1.0"


def test_report_validates_secondary_finding_and_primary_link():
    cfg = ROOT / "profiles/demo"
    normal = ROOT / "examples/traces/normal.blf"
    wire = to_wire(replay(normal, load(cfg, rule_set="demo-suite.yaml")))
    first, second = wire["findings"]
    assert (first["state"], second["state"]) == ("NOT_TRIGGERED", "TRIGGERED")
    assert second["evidence"]
    mismatch = copy.deepcopy(wire)
    mismatch["findings"][1]["evidence"][0]["finding_id"] = first["finding_id"]
    with pytest.raises(ContractError):
        from_wire(mismatch)
    mismatch = copy.deepcopy(wire)
    mismatch["finding"] = second
    with pytest.raises(ContractError):
        from_wire(mismatch)


def test_cli_auto_loads_rule_index_and_exports_both_rules(tmp_path):
    cfg = tmp_path / "验证配置"
    shutil.copytree(ROOT / "profiles/demo", cfg)
    shutil.copyfile(cfg / "rules/demo-suite.yaml", cfg / "rules/index.yaml")
    out = tmp_path / "多规则报告"
    run = call("diagnose", "--profile", cfg, "--log", LOG, "--out", out)
    assert run.returncode == 0, run.stderr
    data = json.loads((out / "report.json").read_text(encoding="utf-8"))
    html = (out / "report.html").read_text(encoding="utf-8")
    assert [item["state"] for item in data["findings"]] == ["TRIGGERED", "NOT_TRIGGERED"]
    assert all(item["name"] in html for item in data["findings"])
    (cfg / "rules/index.yaml").write_text("rules: [rex.yaml, rex.yaml]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="重复"):
        load(cfg)


def test_version_gate_applies_to_every_rule():
    cfg = ROOT / "profiles/demo"
    raw = replay(LOG, load(cfg, rule_set="demo-suite.yaml"), version="OTHER")
    assert all(r["state"] == "UNKNOWN" and r["reason"] == "VERSION_MISMATCH" for r in raw["findings"])
