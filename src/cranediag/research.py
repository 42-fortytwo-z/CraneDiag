"""Read-only analysis of observed events for the R&D edition."""
from dataclasses import asdict, dataclass
from pathlib import Path

from . import dm1, service_faults as evidence
from .domain.frames import ReplayCancelled
from .vehicles import VEHICLE_LABELS, VehicleStore


@dataclass(frozen=True)
class Event:
    kind: str
    name: str
    channel: int
    source: str
    signal: str
    frame: int
    count: int
    start_ns: int
    end_ns: int
    first: str | None
    last: str | None

    @property
    def time_text(self):
        if self.first:
            return evidence.local_text(self.first)[11:]
        return f"{self.start_ns / 1e9:.3f} s"

    @property
    def result(self):
        if self.kind in ("历史报码", "现象线索"):
            return "待核对"
        return "报文记录"


def observed(report):
    review = report["service"]
    for protocol, kind in (("DM1", "当前报码"), ("DM2", "历史报码")):
        for row in report["reports"][protocol]["dtc_summary"]["groups"]:
            first, last = row["first"], row["last"]
            yield Event(kind, evidence.code_label(row), row["channel"], f'地址 0x{row["source_address"]:02X}',
                        protocol, first["frame_sequences"][0], row["reports"], int(first["start_ns"]),
                        int(last["start_ns"]), row["first_seen"], row["last_seen"])
    for row in report["dbc_faults"]["groups"]:
        first, last = row["first"], row["last"]
        desc = row["description"] or row["signal"]
        label = {"Fault": "故障", "Error": "异常"}.get(row["state"], row["state"])
        yield Event("故障信号", f"{desc} · {label}", row["channel"], row["can_id"], row["signal"],
                    first["frame_sequences"][0], row["reports"], int(first["start_ns"]), int(last["start_ns"]),
                    row["first_seen"], row["last_seen"])
    for row in review["findings"]:
        yield Event("现象线索", row["stage"], row["channel"], row["label"], row["rule"],
                    row["first_frame"], row["attempts"], row["start_ns"], row["end_ns"],
                    row["first_seen"], row["last_seen"])


def analyze(path, *, cancelled, vehicle, store=None):
    if vehicle not in VEHICLE_LABELS:
        raise ValueError("请选择正确车型")
    store = store or VehicleStore()
    notes = []
    try:
        dbcs = store.dbc_files(vehicle)
        if not dbcs or any(not f.is_file() for f in dbcs):
            notes.append("车型 DBC 不完整，部分信号可能缺失")
        dbcs = [f for f in dbcs if f.is_file()]
    except (OSError, ValueError):
        dbcs = []
        notes.append("无法读取 DBC 配置")
    try:
        catalog = store.load(vehicle)
    except (OSError, ValueError):
        catalog = None
    if catalog is None:
        notes.append("缺少有效故障码表，保留原始报码")
    scan = evidence.ServiceScan(vehicle, dbcs)
    report = dm1.inspect_faults(Path(path), cancelled=cancelled, dbc_files=dbcs, on_frame=scan.accept)
    evidence.add_descriptions(report, catalog)
    summary = report["service"] = scan.finish(path, report, cancelled)
    summary["catalog"] = {"source": catalog.source, "sha256": catalog.sha256} if catalog else None
    evidence.add_record_times(report)
    if cancelled():
        raise ReplayCancelled()
    for note in (summary["note"], report["dbc_faults"]["error"]):
        if note:
            notes.append(str(note))
    if report["dbc_faults"]["ambiguous_frames"]:
        notes.append("有定义冲突的报文已跳过")
    order = {"当前报码": 0, "故障信号": 0, "历史报码": 1, "现象线索": 2}
    events = sorted(observed(report), key=lambda r: (order[r.kind], r.start_ns, r.frame))
    report["engineering"] = {"vehicle": vehicle, "notes": notes, "events": [
        asdict(event) for event in events]}
    return report, events
