"""Evidence from a single read-only scan."""
from collections import defaultdict
from dataclasses import asdict

import cantools

from . import symptoms
from .adapters.timestamps import display_time
from .traffic import checked_log

def add_record_times(report):
    """The result order follows the service table. Never infer onset from a historical DTC."""
    service = report["service"]
    source = report["stats"].get("timebase", {})
    origin = source.get("origin_ns")
    service["time"] = {"zone": "UTC+08:00" if origin is not None else None,
                       "source": source.get("source", "relative"),
                       "first_frame": display_time(origin, 0)}
    for protocol in ("DM1", "DM2"):
        for group in report["reports"][protocol]["dtc_summary"]["groups"]:
            set_times(group, origin, group["first"]["start_ns"], group["last"]["start_ns"])
            group["time_meaning"] = "historical_report_received" if protocol == "DM2" else "report_received"
    for group in report["dbc_faults"]["groups"]:
        set_times(group, origin, group["first"]["start_ns"], group["last"]["start_ns"])
    for group in service["findings"]:
        set_times(group, origin, group["start_ns"], group["end_ns"])


def set_times(group, origin, first, last):
    group["first_seen"] = display_time(origin, first)
    group["last_seen"] = display_time(origin, last)


def row_times(report):
    service = report["service"]
    records = [
        *report["reports"]["DM1"]["dtc_summary"]["groups"],
        *report["dbc_faults"]["groups"],
        *service["findings"],
        *report["reports"]["DM2"]["dtc_summary"]["groups"],
    ]
    return [(item["first_seen"], item["last_seen"]) for item in records]


def local_text(value):
    return value[:23].replace("T", " ") if value else ""


def fault_clock(first, last, historical=False):
    if not first:
        return "没有可靠的日历时间，以下为距首帧的时间"
    label = "历史报码收到时间" if historical else "首次记录"
    end = local_text(last)
    if last and first[:10] == last[:10]:
        end = end[11:]
    tail = f"   ·   末次 {end}" if last and first != last else ""
    return f"{label}  {local_text(first)}{tail}  （北京时间）"


def frame_row(f, origin=None):
    return (f.sequence, f"{f.t_ns / 1e9:.6f}", f.channel, f"0x{f.arbitration_id:X}",
            "RX" if f.is_rx else "TX", f.data.hex(" ").upper(), local_text(display_time(origin, f.t_ns)))


def find_frame(log, *, sequence, digest, cancelled):
    with checked_log(log, cancelled) as (source, current):
        if current != digest:
            raise ValueError("原日志已变化，请重新分析")
        for f in source.frames():
            if f.sequence == sequence:
                return frame_row(f, source.first_wall_ns)
    raise ValueError("找不到对应的原始帧")


def add_descriptions(report, catalog):
    index = catalog.j1939_index() if catalog else {}
    for kind in ("DM1", "DM2"):
        for group in report["reports"][kind]["dtc_summary"]["groups"]:
            rows = index.get((group["spn"], group["fmi"]), ())
            group["catalog_matches"] = [
                {"description": r.description, "ecu": r.ecu, "sheet": r.sheet, "row": r.row} for r in rows
            ]


def code_label(entry):
    code = f'SPN {entry["spn"]} / FMI {entry["fmi"]}'
    descriptions = list(dict.fromkeys(item["description"] for item in entry["catalog_matches"]
                                    if item["description"]))
    if len(descriptions) == 1:
        return f"{descriptions[0]} · {code}"
    return f"{code} · {len(descriptions)} 个候选" if descriptions else code


class ServiceScan:
    def __init__(self, vehicle, files):
        self.vehicle = vehicle
        self.trackers = {}
        self.by_signal = defaultdict(list)
        self.pending = defaultdict(list)
        self.groups = {}
        self.t_ns = None
        self.problem = ""
        try:
            self.bindings, self.sources = symptoms._bindings(None, vehicle, files)
        except (OSError, ValueError, cantools.errors.Error, cantools.database.UnsupportedDatabaseFormatError):
            self.bindings, self.sources = {}, []
            self.problem = "车型 DBC 读取失败，未执行现象筛查"
        for name, keys in symptoms.FIELDS.items():
            for key in set(keys):
                self.by_signal[key].append(name)

    def accept(self, f):
        if not f.is_rx or f.is_remote_frame or f.is_error_frame or f.dlc != len(f.data):
            return
        key = f.arbitration_id, f.is_extended_id, f.is_fd, f.dlc
        binding = self.bindings.get(key)
        if binding is None:
            return
        if self.t_ns != f.t_ns:
            self.flush()
            self.t_ns = f.t_ns
        for item in symptoms._sample(f, *binding):
            for name in self.by_signal[item.key]:
                self.pending[f.channel, name].append(item)

    def flush(self):
        for key, samples in self.pending.items():
            channel, name = key
            if key not in self.trackers:
                self.trackers[key] = symptoms.tracker_for(name, self.vehicle)
            tracker = self.trackers[key]
            tracker.accept(samples)
            if tracker.attempts:
                self.collect(channel, name, tracker.attempts)
                tracker.attempts.clear()
        self.pending.clear()

    def collect(self, channel, name, attempts):
        for ap in attempts:
            if ap.status != "SUPPORTED":
                continue
            key = name, channel, ap.stage
            if key not in self.groups:
                self.groups[key] = {
                    "rule": name, "label": symptoms.SYMPTOMS[name], "stage": ap.stage,
                    "channel": channel, "attempts": 0, "first_frame": ap.start.frame,
                    "start_ns": ap.start.time_ns, "evidence": [asdict(e) for e in ap.evidence.values()],
                }
            self.groups[key]["attempts"] += 1
            self.groups[key]["end_ns"] = ap.end_ns

    def finish(self, log, report, cancelled):
        self.flush()
        for (channel, name), tracker in self.trackers.items():
            self.collect(channel, name, tracker.finish())
        stats = report["stats"]
        quality = stats.get("capture_quality") or {}
        incomplete = (quality.get("state", "COMPLETE") != "COMPLETE" or any(
            stats.get("reader_quality", {}).get(k) for k in ("invalid_timestamp", "out_of_order")))
        groups = [] if incomplete else sorted(self.groups.values(), key=lambda g: g["first_frame"])
        if incomplete:
            self.problem = "采集或时间戳不完整，仅显示已观察到的报码与故障位"
        elif not self.bindings:
            self.problem = self.problem or "未加载匹配的已验证 DBC，无法进行现象筛查"
        return {"vehicle": self.vehicle, "version": symptoms.VERSION, "dbc": self.sources,
                "rules_observed": len({name for _, name in self.trackers}),
                "rule_count": len(symptoms.SYMPTOMS), "findings": groups,
                "note": self.problem}
