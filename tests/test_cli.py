import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

def call(*args):
    return subprocess.run([sys.executable, "-m", "cranediag", *map(str, args)],
                          capture_output=True, text=True)

@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("demo")
    r = call("demo", "generate", "--out", root)
    assert r.returncode == 0, r.stderr
    return root

@pytest.mark.parametrize("ext", ["asc", "blf"])
@pytest.mark.parametrize(("case", "phenomenon", "cause"), [
    ("normal", "NOT_TRIGGERED", "NOT_EVALUATED"),
    ("abnormal", "TRIGGERED", "SUPPORTED"),
    ("missing", "TRIGGERED", "INSUFFICIENT"),
    ("stale", "UNKNOWN", "NOT_EVALUATED"),
    ("short", "UNKNOWN", "NOT_EVALUATED"),
])
def test_replay(demo, tmp_path, ext, case, phenomenon, cause):
    log = demo / f"{case}.{ext}"
    out = tmp_path / "中文报告"
    r = call("diagnose", "--profile", ROOT / "profiles/demo",
             "--log", log, "--out", out)
    assert r.returncode == 0, r.stderr
    data = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert data["demo"] is True
    assert data["session"]["source_sha256"] == hashlib.sha256(log.read_bytes()).hexdigest()
    finding = data["finding"]
    assert (finding["state"], finding["cause_state"]) == (phenomenon, cause)
    assert data["stats"]["decoded_by_bus"]["drive"] > 0
    assert data["stats"]["decoded_by_bus"]["range"] > 0
    assert data["stats"]["decoded_extended"] > 0
    assert data["stats"]["unknown_id"] > 0
    if case == "abnormal":
        evidence = finding["evidence"]
        assert all(isinstance(e["frame_seq"], int) for e in evidence)
        assert any(e["alias"] == "reserve" and e["value"] == 12 for e in evidence)
        assert any(e["alias"] == "latch" and e["value"] == 1 for e in evidence)
    assert "DEMO" in (out / "report.html").read_text(encoding="utf-8")

def test_version_mismatch(demo, tmp_path):
    r = call("diagnose", "--profile", ROOT / "profiles/demo",
             "--log", demo / "abnormal.blf", "--out", tmp_path,
             "--software-version", "unverified")
    assert r.returncode == 0, r.stderr
    data = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert data["finding"]["state"] == "UNKNOWN"
    assert data["finding"]["reason"] == "VERSION_MISMATCH"

def test_help():
    r = call("--help")
    assert r.returncode == 0 and "diagnose" in r.stdout

def test_truncated_blf_is_rejected(demo, tmp_path):
    bad = tmp_path / "cut.blf"
    bad.write_bytes((demo / "abnormal.blf").read_bytes()[:-15])
    r = call("diagnose", "--profile", ROOT / "profiles/demo",
             "--log", bad, "--out", tmp_path / "reports")
    assert r.returncode == 2 and not (tmp_path / "reports").exists()

def test_report_import_honors_exported_contract(demo, tmp_path):
    out = tmp_path / "输出"
    result = call("diagnose", "--profile", ROOT / "profiles/demo",
                  "--log", demo / "missing.asc", "--out", out)
    assert result.returncode == 0, result.stderr
    exported = out / "report.json"
    result = call("inspect-report", "--input", exported)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["schema_version"] == "1.0"
    assert data["finding"]["state"] == "TRIGGERED"
    assert data["finding"]["cause_state"] == "INSUFFICIENT"
    assert isinstance(data["session"]["elapsed_ns"], str)
