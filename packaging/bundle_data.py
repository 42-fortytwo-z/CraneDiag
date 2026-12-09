"""Explicit resource allowlist: no company DBC, case files or full repo trees."""
from pathlib import Path

RESOURCES = (
    "profiles/demo/manifest.yaml", "profiles/demo/channels.yaml",
    "profiles/demo/signals.yaml", "profiles/demo/drive.dbc", "profiles/demo/range.dbc",
    "profiles/demo/rules/rex.yaml", "examples/traces/abnormal.blf",
)
SCHEMAS = ("session", "evidence", "finding", "report")


def datas(root: Path, *, edition="service"):
    entries = [(root / item, Path(item).parent.as_posix()) for item in RESOURCES]
    if edition == "engineering":
        entries.extend([
            (root / "profiles/demo/timing.json", "profiles/demo"),
            (root / "profiles/demo/rules/demo-suite.yaml", "profiles/demo/rules"),
            (root / "profiles/demo/rules/run-demo.yaml", "profiles/demo/rules"),
        ])
    entries.extend((root / "src/cranediag/schemas" / f"{name}.schema.json",
                    "cranediag/schemas") for name in SCHEMAS)
    entries.append((root / "src/cranediag/assets/cranediag.ico", "cranediag/assets"))
    for source, _ in entries:
        if not source.is_file() or source.resolve() != source:
            raise ValueError(f"Invalid release resource: {source.name}")
    return [(str(source), target) for source, target in entries]
