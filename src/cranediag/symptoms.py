"""Read-only, trace-backed checks for the service symptom workflow."""

from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from hashlib import sha256
from itertools import groupby
import json
import math
import re
import unicodedata

import cantools
from cantools.database.errors import DecodeError

from .capture import read_capture_quality
from .symptom_checks import CHECKS, SIGNALS
from .traffic import checked_log
from .vehicles import VehicleStore

SYMPTOMS = {"ready": "上不了高压／上不了 READY", "rex": "增程器不起机",
            **{key: check.label for key, check in CHECKS.items()}}
GROUPS = (
    ("现场常选", ("ready", "shift", "no_drive", "rex", "slow_charge", "air_compressor", "pto", "charging")),
    ("高压上电与配电", ("aux_relay", "drive_relay", "upper_relay", "hvil", "insulation", "emergency_stop")),
    ("供电与动力电池", ("low_voltage", "dcdc", "battery_temperature", "battery_voltage", "battery_soc")),
    ("行驶、制动与转向", ("drive_mode", "accelerator", "traction_limit", "steering", "air_pressure", "brake_system")),
    ("电机与冷却", ("drive_motor", "amcu", "motor_cooling")),
    ("增程器", ("rex_stop", "generation", "fuel_low")),
    ("通信与仪表", ("communication", "instrument")),
)
ALIASES = {
    "ready": ("上不了高压", "无法上高压", "上高压失败", "高压上电失败", "高压上不去", "无法上READY", "READY不上", "上不了READY"),
    "rex": ("增程器有需求但未启机", "增程器无法启机", "增程器启动失败", "增程器不启动", "增程器不启机", "增程器启不来", "有需求但没启机", "保电后无法启机"),
    **{key: check.aliases for key, check in CHECKS.items()},
}
STATUS = {"SUPPORTED": "现象有证据", "NOT_REPRODUCED": "本段未复现", "INSUFFICIENT": "证据不足"}
VERSION = "3"

# Reviewed CAN2/CAN5/CAN6 definitions from the local 26/27 engineering configurations.
DBC_HASHES = {
    "26": {"a6468af3777e07329dbe39f08b7494aef62076bee2a324d13ecf815a7b2de31b": "CAN2",
           "7cd64b1e28d292f9b7db0c22e504cd25d96dae019ced3ad865b165b1ddada222": "CAN5",
           "e56be098f357787b3e6aac91b6db98e846727e2138a126ae994b5286c20dee8e": "CAN6"},
    "27": {"2949482f37cc2acd1be0b940fd9731e447b08900f1399ac3de8a43162b88ccc9": "CAN2",
           "7cc0954998f2df0fd52bcf4df38c38b6e38bcc35896f085d9a332de80c5510ac": "CAN5",
           "5c4a2c3744dbfc55a4dcd3dd13d6547e66c3fa6196774903a009c874087606ec": "CAN6"},
}
# 27 款故障表 VCU 行 87 logs these controller flow states. The TBD durations
# on other rows are never used to infer a timeout from a trace.
HV_FAILURES = {"26": {}, "27": dict.fromkeys((20, 21, 25), "BMS 高压上电失败")}
READY_BLOCKERS = (
    ("emergency_switch", (1,), "本次上电期间观察到急停硬线开关按下"),
    ("rcu_emergency_off", (1,), "本次上电期间 RCU 发出高压急停请求"),
    ("vcu_hvil", (1,), "本次上电期间 VCU 报告高压互锁异常"),
    ("bms_hvil", (1,), "本次上电期间 BMS 报告高压互锁异常"),
    ("display_hvil", (1,), "本次上电期间整车显示高压互锁异常"),
    ("bms_isolation", (1, 2, 3), "本次上电期间 BMS 报告绝缘报警"),
    ("isolation_level", (1, 2, 3), "本次上电期间整车报告绝缘报警"),
    ("drive_precharge_state", (3,), "本次上电期间 PDU 反馈主驱预充失败"),
    ("aux_precharge_state", (3,), "本次上电期间 PDU 反馈辅驱预充失败"),
    ("drive_main_fault", (1, 2), "本次上电期间 PDU 报告主驱正继电器异常"),
    ("aux_main_fault", (1, 2), "本次上电期间 PDU 报告辅驱主正继电器异常"),
)
RCU_STATES = {0: "初始化", 1: "未激活", 2: "待机", 3: "启动中", 4: "停机中", 5: "怠速",
              6: "怠速充电", 7: "正常充电", 8: "靠边停车", 9: "高压电池放电"}
RCU_RUNNING = (5, 6, 7)
SPECS = {
    "ignition": ("钥匙 ON", {"VCU_HW": "VCU_bKeyOn"}, {0: "OFF", 1: "ON"}),
    "ready_request": ("钥匙 Start 请求", {"VCU_HW": "VCU_bKeyStrt"}, {0: "未请求", 1: "已请求"}),
    "hv_stage": ("高压流程 ID", {"VCU_DisplayDiagInf1": "VCU_VehBHVMID"}, None),
    "ready": ("整车 READY", {"VCU_IC1": "VCU_Ready", "V2A_info2": "VCU_Ready"}, {0: "未就绪", 1: "已就绪"}),
    "hv_relay": ("高压电池继电器状态", {"VCU_RCUCmd1": "VCU_bHVBatRlySt"}, {0: "断开", 1: "闭合"}),
    "bms_command": ("BMS 主正继电器命令", {"VCU_BMSCmd": "V2B_CMD_MainPosRelayST"}, {1: "上电", 2: "下电"}),
    "bms_relay": ("BMS 主正继电器反馈", {"B2V_ST1": "B2V_ST1_MainPosRelaySt"}, {1: "断开", 2: "闭合"}),
    "precharge": ("下车辅驱预充反馈", {"PDU1_State1": "PDU1_DownAuxPrechrgPosRelaySt"}, {1: "断开", 2: "闭合"}),
    "aux_relay": ("下车辅驱主正反馈", {"PDU1_State1": "PDU1_DownAuxMainPosRelaySt"}, {1: "断开", 2: "闭合"}),
    "force_request": ("强制启机信号", {"VCU_RCUCmd1": "VCU_bForcStrtBtn"}, {0: "未请求", 1: "已请求"}),
    "start_request": ("VCU 发动机启机请求", {"VCU_RCUCmd1": "VCU_bEngStrtReqFrmVeh"}, {0: "未请求", 1: "已请求"}),
    "rcu_state": ("RCU 状态", {"RCU_State2": "RCU_stREX"}, RCU_STATES),
    "rcu_inhibit": ("RCU 禁止或限制状态", {"RCU_State2": "RCU_stREXErrDeg"},
                    {0: "正常", 1: "降功率", 2: "强制怠速", 3: "禁止激活", 4: "高压断开"}),
    "rpm": ("发动机转速 (rpm)", {"RCU_State1": "RCU_nEngActSpdTxi"}, None),
    "mode_request": ("下车动力模式请求", {"MP5_DWN": "MP5Dwn_PwrModReq"},
                     {0: "无请求", 1: "混动模式", 2: "纯电模式"}),
    **{key: (signal.label, {signal.message: signal.name}, signal.values) for key, signal in SIGNALS.items()},
}
FIELDS = {
    "ready": ("ignition", "ready_request", "hv_stage", "bms_command", "precharge", "aux_relay", "bms_relay", "hv_relay", "ready",
              *(key for key, _, _ in READY_BLOCKERS)),
    "rex": ("mode_request", "force_request", "hv_relay", "start_request", "rcu_inhibit", "rcu_state", "rpm",
            "fuel_level_low", "rcu_emergency_off"),
    **{key: check.fields for key, check in CHECKS.items()},
}
EXPECTED = {
    "ignition": "有效的上电操作", "ready_request": "观察到 Start 请求边沿", "hv_stage": "按高压流程推进",
    "ready": "进入 READY", "hv_relay": "高压电池继电器闭合", "bms_command": "发出上电命令",
    "bms_relay": "主正继电器闭合", "precharge": "预充阶段有闭合反馈", "aux_relay": "辅驱主正闭合",
    "force_request": "按现场操作判断", "start_request": "VCU 发出启机请求", "rcu_state": "由启动中进入运行",
    "rcu_inhibit": "无禁止激活或高压断开", "rpm": "运行时有有效转速", "mode_request": "按现场工况判断",
    **{key: signal.expected for key, signal in SIGNALS.items()},
}


def match_symptoms(text):
    def normalize(value):
        return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", value).casefold())

    text = normalize(text)
    matches = []
    for key, label in SYMPTOMS.items():
        for word in (label, *ALIASES[key]):
            matches.extend((match.start(), -match.end(), key)
                           for match in re.finditer(re.escape(normalize(word)), text))
    # Keep the more specific phrase where two matches overlap, e.g. retain
    # 上装上不了高压 instead of also selecting generic 上不了高压 at that offset.
    found = set()
    covering_start = covering_end = -1
    for start, neg_end, key in sorted(matches):
        end = -neg_end
        if end < covering_end or (end == covering_end and start > covering_start):
            continue
        found.add(key)
        if end > covering_end:
            covering_start, covering_end = start, end
    return tuple(key for key in SYMPTOMS if key in found)


def read_note(log, source_hash):
    if read_capture_quality(log, source_hash) is None:
        return None
    try:
        with log.with_name("symptom_input.json").open("rb") as stream:
            raw = stream.read(256 * 1024 + 1)
        note = json.loads(raw) if len(raw) <= 256 * 1024 else None
    except (OSError, ValueError, RecursionError):
        return None
    if isinstance(note, dict) and isinstance(note.get("text"), str) and note.get("rule") in (*SYMPTOMS, None):
        return note
    return None


@dataclass(frozen=True, slots=True)
class Evidence:
    key: str
    value: int | float | None
    time_ns: int
    frame: int
    channel: int
    can_id: int
    data_hex: str
    direction: str
    max_age_ns: int

    @property
    def meaning(self):
        states = SPECS[self.key][2] or {}
        return "无效值" if self.value is None else str(states.get(self.value, self.value))


@dataclass(slots=True)
class Attempt:
    start: Evidence
    end_ns: int
    status: str = "INSUFFICIENT"
    stage: str = ""
    evidence: dict[str, Evidence] = field(default_factory=dict)
    reached_ready_request: bool = False
    starting_seen: bool = False
    request_seen: bool = False


def _sample_updates(samples):
    updated = {}
    for sample in samples:
        earlier = updated.get(sample.key)
        if earlier is not None and earlier.value != sample.value:
            sample = replace(sample, value=None)
        updated[sample.key] = sample
    return updated


class SymptomTracker:
    def __init__(self, symptom, *, hv_failures=None):
        self.symptom = symptom
        self.hv_failures = hv_failures or {}
        self.latest = {}
        self.attempts = []
        self.active = None
        self.time_ns = 0

    def fresh(self, key):
        value = self.latest.get(key)
        if value is not None and value.value is not None and self.time_ns - value.time_ns <= value.max_age_ns:
            return value
        return None

    def value(self, key):
        value = self.fresh(key)
        return value.value if value is not None else None

    def accept(self, samples):
        if not samples:
            return
        self.time_ns = samples[0].time_ns
        previous = {key: self.value(key) for key in ("ignition", "ready_request", "bms_command",
                                                     "start_request", "force_request", "hv_stage", "ready")}
        updated = _sample_updates(samples)
        self.latest.update(updated)
        rising = {key for key, sample in updated.items() if sample.value == 1 and previous.get(key) == 0}
        if ("bms_command" in updated and self.value("bms_command") == 1 and previous["bms_command"] == 2):
            rising.add("bms_command")
        triggers = ("ready_request", "ignition", "bms_command") if self.symptom == "ready" else (
            "start_request", "force_request")
        trigger = next((updated[key] for key in triggers if key in rising), None)
        if trigger is not None:
            repeat = self.active is not None and trigger.key in self.active.evidence and (
                self.active.start.key == trigger.key or (trigger.key == "ready_request" and self.active.reached_ready_request))
            if repeat:
                self.complete("INSUFFICIENT", self.pending_stage())
            if self.active is None:
                if self.symptom == "ready" and self.value("ready") == 1:
                    return
                self.active = Attempt(trigger, self.time_ns)
                self.remember(trigger.key, trigger)
        if self.active is None:
            return
        self.active.end_ns = self.time_ns
        self.active.reached_ready_request |= "ready_request" in rising and previous["ready"] == 0
        self.active.request_seen |= self.value("start_request") == 1
        self.active.starting_seen |= self.value("rcu_state") == 3 and self.after_start("rcu_state")
        for key in FIELDS[self.symptom]:
            value = self.fresh(key)
            if value is not None:
                self.remember(key, value)
        if self.symptom == "ready":
            self.check_ready(previous["hv_stage"], previous["ready"])
        else:
            self.check_rex()

    def remember(self, key, value):
        if key != self.active.start.key or key not in self.active.evidence:
            self.active.evidence[key] = value

    def after_start(self, key):
        value = self.fresh(key)
        return value is not None and value.time_ns >= self.active.start.time_ns

    def check_ready(self, previous_phase, previous_ready):
        phase = self.value("hv_stage")
        ready = self.value("ready")
        ignition = self.value("ignition")
        if ignition == 0 or self.value("bms_command") == 2 and self.active.start.key == "bms_command":
            self.complete("INSUFFICIENT", "上电或 READY 核对期间观察到下电")
        elif (ignition == 1 and ready == 0 and phase in self.hv_failures
              and previous_phase is not None and previous_phase != phase):
            self.complete("SUPPORTED", self.hv_failures[phase])
        elif ignition == 1 and ready == 0:
            for key, states, stage in READY_BLOCKERS:
                if self.value(key) in states and self.after_start(key):
                    self.complete("SUPPORTED", stage)
                    break
        elif ready == 1 and previous_ready == 0 and self.active.reached_ready_request:
            self.complete("NOT_REPRODUCED", "本次 READY 请求已完成，整车进入 READY")

    def check_rex(self):
        request = self.value("start_request")
        force = self.value("force_request")
        state = self.value("rcu_state")
        inhibit = self.value("rcu_inhibit")
        rpm = self.value("rpm")
        if ((request == 1 or force == 1) and state is not None
                and state not in RCU_RUNNING and inhibit in (3, 4) and self.after_start("rcu_inhibit")):
            stage = "RCU 禁止激活" if inhibit == 3 else "RCU 反馈高压断开"
            self.complete("SUPPORTED", stage)
        elif (request == 1 and self.active.starting_seen and state in RCU_RUNNING and inhibit == 0
              and rpm is not None and rpm > 0 and self.after_start("rpm")):
            self.complete("NOT_REPRODUCED", "本次启机请求已完成，RCU 进入运行状态")
        elif request == 0 and self.active.request_seen:
            self.complete("INSUFFICIENT", self.pending_stage())

    def pending_stage(self):
        if self.symptom == "ready":
            if self.value("ready") is None:
                return "缺少有效的整车 READY 反馈"
            if not self.active.reached_ready_request and self.value("hv_relay") == 1:
                return "观察到电池继电器闭合，未观察到 READY 请求边沿"
            if self.value("hv_relay") is None:
                return "缺少有效的高压电池继电器状态"
            if self.value("hv_relay") == 1:
                return "电池继电器闭合，尚未确认整车 READY"
            return "尚未观察到高压就绪，缺少明确失败状态或已核实时限"
        if not self.active.request_seen:
            return "观察到强制启机信号，尚未确认 VCU 已发送启机请求"
        if self.value("start_request") is None or self.value("rcu_state") is None:
            return "启机请求或 RCU 反馈缺失或已过期"
        if not self.active.starting_seen:
            return "VCU 发出启机请求，尚未确认 RCU 进入启动状态"
        return "RCU 曾进入启动，缺少运行确认或明确的禁止信号"

    def complete(self, status, stage):
        self.active.status = status
        self.active.stage = stage
        self.attempts.append(self.active)
        self.active = None

    def finish(self):
        if self.active is not None:
            self.complete("INSUFFICIENT", self.pending_stage())
        return self.attempts


class StatusTracker(SymptomTracker):
    @staticmethod
    def matches(case, current, previous, updated):
        def conditions_hold(conditions, observed):
            return all(key in observed and observed[key].value in values for key, values in conditions)

        if not conditions_hold(case.conditions, current) or not conditions_hold(case.before, previous):
            return False
        if any(key not in updated or updated[key].value == previous[key].value for key, _ in case.before):
            return False
        if any(key not in current or current[key].value <= 0 for key in case.positive):
            return False
        if (key := case.rising_value) is not None:
            if key not in previous or key not in current or current[key].value <= previous[key].value:
                return False
        if case.equal is not None:
            left, right = case.equal
            return left in current and right in current and current[left].value == current[right].value
        return True

    def accept(self, samples):
        if not samples:
            return
        self.time_ns = samples[0].time_ns
        fields = FIELDS[self.symptom]
        previous = {key: value for key in fields if (value := self.fresh(key)) is not None}
        updated = _sample_updates(samples)
        self.latest.update(updated)
        current = {key: value for key in fields if (value := self.fresh(key)) is not None}
        case = next((case for case in CHECKS[self.symptom].cases if self.matches(case, current, previous, updated)), None)
        decision_keys = () if case is None else (
            tuple(key for key, _ in case.conditions) + case.positive + (case.equal or ())
            + ((case.rising_value,) if case.rising_value is not None else ()))
        if self.active is not None and (case is None or case.stage != self.active.stage
                                        or any(key not in previous for key in decision_keys)):
            self.complete(self.active.status, self.active.stage)
        if case is None:
            return
        if self.active is None:
            start = max((current[key] for key in decision_keys), key=lambda sample: (sample.time_ns, sample.frame))
            self.active = Attempt(start, self.time_ns, case.status, case.stage, {start.key: start})
            for key, _ in case.before:
                self.active.evidence[f"before:{key}"] = previous[key]
            if case.rising_value is not None:
                self.active.evidence[f"before:{case.rising_value}"] = previous[case.rising_value]
        self.active.end_ns = self.time_ns
        for key, value in current.items():
            self.remember(key, value)

    def finish(self):
        if self.active is not None:
            self.complete(self.active.status, self.active.stage)
        return self.attempts


def tracker_for(symptom, vehicle):
    if symptom in CHECKS:
        return StatusTracker(symptom)
    return SymptomTracker(symptom, hv_failures=HV_FAILURES[vehicle])


def _bindings(symptom, vehicle, paths):
    wanted = defaultdict(list)
    fields = FIELDS[symptom] if symptom is not None else dict.fromkeys(
        key for names in FIELDS.values() for key in names
    )
    for key in fields:
        for message, name in SPECS[key][1].items():
            wanted[message].append((key, name))
    bindings, sources, conflicts = {}, [], set()
    for path in paths:
        with path.open("rb") as stream:
            raw = stream.read(4 * 1024**2 + 1)
        digest = sha256(raw).hexdigest()
        bus = DBC_HASHES[vehicle].get(digest)
        if bus is None or bus == "CAN2" and not wanted.keys() & {"IC1", "ETC1", "ABS_EBC1"}:
            continue
        db = cantools.database.load_string(raw.decode("gb18030"), database_format="dbc", strict=False)
        matched_source = False
        for message in db.messages:
            if message.name == "VCU_DisplayDiagInf1" and bus != "CAN6":
                continue
            signals = {signal.name: signal for signal in message.signals}
            matched = [(key, signals[name]) for key, name in wanted.get(message.name, ()) if name in signals]
            if matched and message.cycle_time:
                ident = (message.frame_id, message.is_extended_frame, message.is_fd, message.length)
                if symptom is None and (ident in bindings or ident in conflicts):
                    conflicts.add(ident)
                    bindings.pop(ident, None)
                    continue
                bindings[ident] = (message, matched)
                matched_source = True
        if matched_source:
            sources.append({"name": path.name, "sha256": digest, "bus": bus})
    return bindings, sources


def _sample(frame, message, signals):
    try:
        values = message.decode(frame.data, decode_choices=False, allow_truncated=False)
    except (DecodeError, ValueError):
        return
    for key, signal in signals:
        value = values.get(signal.name)
        states = SPECS[key][2]
        if (value is not None and (not math.isfinite(value) or (states is not None and value not in states)
                                  or (signal.minimum is not None and value < signal.minimum)
                                  or (signal.maximum is not None and value > signal.maximum))):
            value = None
        yield Evidence(key, value, frame.t_ns, frame.sequence, frame.channel, frame.arbitration_id,
                       frame.data.hex(" ").upper(), "RX", message.cycle_time * 3_000_000)


def _summarize(trackers, symptom):
    attempts, observed = [], []
    for channel, tracker in sorted(trackers.items()):
        for attempt in tracker.finish():
            evidence = [asdict(value) for value in attempt.evidence.values()]
            attempts.append({"channel": channel, "status": attempt.status, "stage": attempt.stage,
                             "start_ns": attempt.start.time_ns, "end_ns": attempt.end_ns, "evidence": evidence})
        observed.extend(asdict(tracker.latest[key]) for key in FIELDS[symptom] if key in tracker.latest)
    return sorted(attempts, key=lambda item: (item["start_ns"], item["channel"])), observed


def inspect(log, *, symptom, vehicle=None, cancelled=None, store=None):
    if symptom not in SYMPTOMS or vehicle is not None and vehicle not in DBC_HASHES:
        raise ValueError("请选择已支持的现象和车型。")
    store = store if store is not None else VehicleStore()
    candidates, sources, blockers = {}, {}, []
    for model in (vehicle,) if vehicle else DBC_HASHES:
        try:
            paths = (path for path in store.dbc_files(model) if path.is_file())
            bindings, files = _bindings(symptom, model, paths)
        except (OSError, ValueError, cantools.errors.Error, cantools.database.UnsupportedDatabaseFormatError):
            bindings, files = {}, []
        if bindings:
            candidates[model] = bindings
            sources[model] = files
    trackers = {model: {} for model in candidates}
    end_ns = 0
    with checked_log(log, cancelled) as (source, digest):
        for t_ns, group in groupby(source.frames(), key=lambda frame: frame.t_ns):
            end_ns = t_ns
            by_channel = {model: defaultdict(list) for model in candidates}
            for frame in group:
                if not frame.is_rx or frame.is_remote_frame or frame.is_error_frame:
                    continue
                ident = (frame.arbitration_id, frame.is_extended_id, frame.is_fd, len(frame.data))
                for model, bindings in candidates.items():
                    if ident in bindings:
                        by_channel[model][frame.channel].extend(_sample(frame, *bindings[ident]))
            for model, channels in by_channel.items():
                for channel, samples in channels.items():
                    tracker = trackers[model].get(channel)
                    if tracker is None:
                        tracker = trackers[model][channel] = tracker_for(symptom, model)
                    tracker.accept(samples)
    for channels in trackers.values():
        for tracker in channels.values():
            tracker.time_ns = end_ns
    available = {model: _summarize(tracks, symptom) for model, tracks in trackers.items()
                 if any(tracker.latest for tracker in tracks.values())}
    models = list(available)
    attempts, observed = next(iter(available.values()), ([], []))
    # Both vehicles may share the same wire layout and result. Only conflicting
    # interpretations require a vehicle choice, and no signals cross channels.
    def comparison(result):
        def normalize(row):
            return {key: value for key, value in row.items() if key != "max_age_ns"}

        attempts, samples = result
        return ([{**a, "evidence": [normalize(s) for s in a["evidence"]]} for a in attempts],
                [normalize(s) for s in samples])

    needs_vehicle = len(models) > 1 and any(comparison(result) != comparison((attempts, observed))
                                            for result in available.values())
    if needs_vehicle:
        attempts, observed = [], []
        blockers.append("两款车型对此报文的解释不同，请选择车型。")
    elif not available:
        blockers.append("未找到与本段报文匹配的已验证 DBC 和信号。")
    elif not attempts:
        hint = CHECKS[symptom].no_result if symptom in CHECKS else (
            "没有观察到完整的上电或启机请求边沿。请核对报文是否覆盖故障复现过程。")
        blockers.append(hint)
    capture_quality = read_capture_quality(log, digest)
    if (capture_quality and capture_quality["state"] != "COMPLETE") or any(
            source.stats.get(key) for key in ("out_of_order", "invalid_timestamp")):
        blockers.append("报文采集或时间戳不完整，结论仅限已观察到的信号。")
        attempts = [{**item, "status": "INSUFFICIENT"} for item in attempts]
    states = {item["status"] for item in attempts}
    status = "SUPPORTED" if "SUPPORTED" in states else (
        "NOT_REPRODUCED" if states == {"NOT_REPRODUCED"} else "INSUFFICIENT")
    return {"schema_version": 1, "symptom": symptom, "rule_version": VERSION,
            "source": log.name, "source_sha256": digest, "vehicles": models,
            "dbc": {model: sources[model] for model in models}, "needs_vehicle": needs_vehicle,
            "status": status, "blockers": blockers, "attempts": attempts, "observed": observed}
