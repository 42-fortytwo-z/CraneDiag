import pytest

from cranediag.symptoms import Evidence, SymptomTracker, match_symptoms, tracker_for


def sample(key, value, ms):
    return Evidence(key, value, ms * 1_000_000, ms + 1, 0, 0x123, "00", "RX", 300_000_000)


def test_aliases_find_a_rule_without_guessing_for_unrelated_text():
    assert match_symptoms("  上不了高压！ ") == ("ready",)
    assert match_symptoms("无法上 READY，增程器不启动") == ("ready", "rex")
    assert match_symptoms("间歇有异响") == ()


def test_rex_reports_starting_then_inhibited_without_a_dtc():
    tracker = SymptomTracker("rex")
    for ms, values in (
        (0, (('start_request', 0), ('rcu_state', 2), ('rcu_inhibit', 0))),
        (20, (('start_request', 1), ('rcu_state', 3))),
        (40, (('start_request', 1), ('rcu_state', 3), ('rcu_inhibit', 3))),
    ):
        tracker.accept([sample(key, value, ms) for key, value in values])
    first, = tracker.finish()
    assert first.status == "SUPPORTED"
    assert first.stage == "RCU 禁止激活"
    assert first.evidence["rcu_inhibit"].frame == 41


def test_ready_retains_a_failed_attempt_followed_by_a_success():
    tracker = SymptomTracker("ready", hv_failures={25: "BMS 高压上电失败"})
    for ms, values in (
        (0, (('ignition', 0), ('ready_request', 0), ('ready', 0), ('hv_stage', 1))),
        (40, (('ignition', 1), ('ready', 0), ('hv_stage', 3))),
        (70, (('hv_stage', 25),)),
        (90, (('ready_request', 1), ('hv_stage', 30))),
        (120, (('ready', 1), ('hv_relay', 1), ('hv_stage', 31))),
    ):
        tracker.accept([sample(key, value, ms) for key, value in values])
    assert [item.status for item in tracker.finish()] == ["SUPPORTED", "NOT_REPRODUCED"]


def test_stale_request_does_not_confirm_an_attempt():
    tracker = SymptomTracker("rex")
    tracker.accept([sample("start_request", 0, 0)])
    tracker.accept([sample("start_request", 1, 20)])
    tracker.accept([sample("rcu_state", 3, 400), sample("rcu_inhibit", 3, 400)])
    attempt, = tracker.finish()
    assert attempt.status == "INSUFFICIENT"


def test_feedback_at_freshness_boundary_is_usable():
    tracker = SymptomTracker("rex")
    tracker.accept([sample("start_request", 0, 0)])
    tracker.accept([sample("start_request", 1, 20)])
    tracker.accept([sample("rcu_state", 3, 320), sample("rcu_inhibit", 3, 320)])
    attempt, = tracker.finish()
    assert attempt.status == "SUPPORTED"


@pytest.mark.parametrize(("text", "key"), [
    ("空压机不打气", "air_compressor"), ("气压低报警", "air_pressure"),
    ("辅驱继电器粘连", "aux_relay"), ("高压互锁断开", "hvil"), ("绝缘报警", "insulation"),
    ("DCDC不工作", "dcdc"), ("插枪充不上电", "charging"), ("挂不上档", "shift"),
    ("纯电切保电失败", "drive_mode"), ("加速踏板信号异常", "accelerator"), ("方向盘没助力", "steering"),
    ("增程器运行中停机", "rex_stop"), ("增程器发电功率不足", "generation"),
])
def test_new_service_terms_match_exactly_one_rule(text, key):
    assert match_symptoms(text) == (key,)


@pytest.mark.parametrize(("symptom", "samples", "evidence_key"), [
    ("air_compressor", {"air_compressor_fault": 1}, "air_compressor_fault"),
    ("air_pressure", {"air_low": 1}, "air_low"),
    ("aux_relay", {"aux_main_fault": 2}, "aux_main_fault"),
    ("hvil", {"bms_hvil": 1}, "bms_hvil"),
    ("insulation", {"isolation_level": 2}, "isolation_level"),
    ("dcdc", {"dcdc_level": 2}, "dcdc_level"),
    ("charging", {"battery_charge_state": 3}, "battery_charge_state"),
    ("shift", {"tcu_shift": 2}, "tcu_shift"),
    ("drive_mode", {"mode_switch_fault": 1}, "mode_switch_fault"),
    ("accelerator", {"accelerator_fault": 1}, "accelerator_fault"),
    ("steering", {"steering_fault": 1}, "steering_fault"),
    ("generation", {"rcu_state": 7, "rcu_inhibit": 1}, "rcu_inhibit"),
])
def test_explicit_signal_states_produce_frame_evidence(symptom, samples, evidence_key):
    tracker = tracker_for(symptom, "27")
    tracker.accept([sample(key, value, 100) for key, value in samples.items()])
    attempt, = tracker.finish()
    assert attempt.status == "SUPPORTED"
    assert attempt.evidence[evidence_key].frame == 101


def test_rcu_abnormal_stop_requires_prior_running_and_active_ignition():
    tracker = tracker_for("rex_stop", "27")
    tracker.accept([sample("rcu_state", 7, 0), sample("ignition", 1, 0), sample("stop_request", 0, 0)])
    tracker.accept([sample("rcu_state", 4, 20), sample("rcu_inhibit", 3, 20)])
    attempt, = tracker.finish()
    assert attempt.status == "SUPPORTED"
    assert attempt.evidence["before:rcu_state"].value == 7


def test_normal_shutdown_and_idle_compressor_do_not_look_like_faults():
    tracker = tracker_for("rex_stop", "27")
    tracker.accept([sample("rcu_state", 7, 0), sample("ignition", 1, 0), sample("stop_request", 0, 0)])
    tracker.accept([sample("rcu_state", 4, 20), sample("ignition", 0, 20), sample("rcu_inhibit", 0, 20)])
    attempt, = tracker.finish()
    assert attempt.status == "NOT_REPRODUCED"

    tracker = tracker_for("air_compressor", "27")
    tracker.accept([sample("air_command", 2, 0), sample("air_compressor_fault", 0, 0)])
    assert not tracker.finish()


def test_stale_generation_state_cannot_turn_a_limitation_flag_into_a_running_fault():
    tracker = tracker_for("generation", "27")
    tracker.accept([sample("rcu_state", 7, 0)])
    tracker.accept([sample("rcu_inhibit", 1, 450)])
    assert not tracker.finish()


@pytest.mark.parametrize(("symptom", "signal_values", "output"), [
    ("charging", {"ac_connected": 1, "battery_charge_state": 1}, "obc_current"),
    ("dcdc", {"dcdc_command": 1, "dcdc_mode": 1, "dcdc_level": 0, "dcdc_voltage": 26}, "dcdc_current"),
])
def test_charging_status_alone_does_not_prove_output(symptom, signal_values, output):
    tracker = tracker_for(symptom, "27")
    tracker.accept([sample(key, value, 0) for key, value in signal_values.items()])
    tracker.accept([sample(output, 0, 20)])
    assert not tracker.attempts and tracker.active is None
    tracker.accept([sample(output, 2, 40)])
    attempt, = tracker.finish()
    assert attempt.status == "NOT_REPRODUCED"
    assert attempt.evidence[output].frame == 41
    assert attempt.start.time_ns == 40_000_000


def test_tcu_transient_mismatch_only_confirms_failure_after_shift():
    tracker = tracker_for("shift", "27")
    tracker.accept([sample("tcu_shift", 1, 0), sample("gear_mismatch", 1, 0)])
    assert not tracker.attempts and tracker.active is None
    tracker.accept([sample("tcu_shift", 0, 20), sample("gear_mismatch", 1, 20)])
    attempt, = tracker.finish()
    assert attempt.status == "SUPPORTED"
    assert attempt.evidence["tcu_shift"].value == 0


def test_dc_charge_requires_an_observed_energy_increase():
    tracker = tracker_for("charging", "26")
    tracker.accept([sample("dc_connected", 1, 0), sample("battery_charge_state", 1, 0), sample("charge_energy", 2, 0)])
    tracker.accept([sample("charge_energy", 0, 20)])
    assert not tracker.attempts and tracker.active is None
    tracker.accept([sample("charge_energy", 1, 40)])
    attempt, = tracker.finish()
    assert attempt.status == "NOT_REPRODUCED"
    assert attempt.evidence["before:charge_energy"].value == 0


@pytest.mark.parametrize(("text", "key", "signal", "value"), [
    ("24V蓄电池报警", "low_voltage", "bms_supply_fault", 1),
    ("电池温度过高", "battery_temperature", "bms_high_temperature", 2),
    ("单体欠压", "battery_voltage", "bms_cell_undervoltage", 1),
    ("SOC突然掉电", "battery_soc", "bms_soc_jump", 1),
    ("驱动电机故障", "drive_motor", "vcu_motor_level", 3),
    ("AMCU电机故障", "amcu", "amcu_fault_level", 3),
    ("电机冷却水泵不转", "motor_cooling", "motor_pump_fault", 1),
    ("车辆限功率", "traction_limit", "drive_power_limit", 1),
    ("ABS灯亮", "brake_system", "vcu_abs_fault", 1),
    ("控制器报文掉线", "communication", "vcu_battery_comm", 1),
    ("仪表黑屏", "instrument", "instrument_comm", 1),
    ("急停触发", "emergency_stop", "emergency_switch", 1),
    ("主驱预充失败", "drive_relay", "drive_precharge_fault", 2),
    ("上装上不了高压", "upper_relay", "upper_main_fault", 1),
    ("油量低报警", "fuel_low", "fuel_level_low", 1),
])
def test_additional_common_symptoms_report_verified_signal_evidence(text, key, signal, value):
    assert match_symptoms(text) == (key,)
    tracker = tracker_for(key, "27")
    tracker.accept([sample(signal, value, 80)])
    attempt, = tracker.finish()
    assert attempt.status == "SUPPORTED"
    assert attempt.evidence[signal].frame == 81


def test_specific_symptom_does_not_hide_a_separate_general_symptom():
    assert match_symptoms("上装上不了高压，后来整车也上不了高压") == ("ready", "upper_relay")
    assert match_symptoms("仪表通讯故障") == ("instrument",)
    assert match_symptoms("仪表通信异常，之后 BMS 通信异常") == ("communication", "instrument")


@pytest.mark.parametrize(("key", "observations"), [
    ("communication", {"ignition": 1}),
    ("instrument", {"ignition": 1, "instrument_wakeup": 0}),
    ("battery_temperature", {"bms_max_temperature": 72}),
    ("low_voltage", {"dcdc_voltage": 20}),
    ("upper_relay", {"upper_command": 1, "upper_main": 1}),
])
def test_missing_fault_feedback_keeps_measurements_as_observations(key, observations):
    tracker = tracker_for(key, "26")
    tracker.accept([sample(field, value, 50) for field, value in observations.items()])
    assert not tracker.finish()
    assert set(tracker.latest) == set(observations)


@pytest.mark.parametrize(("phrase", "key"), [
    ("上不了高压", "ready"), ("挂不了档", "shift"), ("踩油门无动力", "no_drive"),
    ("踩油门没反应", "no_drive"), ("增程器不起机", "rex"), ("充电速度慢", "slow_charge"),
    ("电动空压机故障", "air_compressor"), ("挂不上取力", "pto"),
])
def test_field_phrases_select_symptoms_rather_than_preselecting_a_cause(phrase, key):
    assert match_symptoms(phrase) == (key,)


def test_no_drive_localizes_a_fresh_neutral_feedback_instead_of_assuming_a_pedal_failure():
    tracker = tracker_for("no_drive", "27")
    tracker.accept([sample("accelerator_position", 30, 100), sample("gear_actual", 0, 100),
                    sample("ready", 1, 100), sample("drive_torque_request", 0, 100)])
    attempt, = tracker.finish()
    assert attempt.status == "SUPPORTED" and "空挡" in attempt.stage
    assert attempt.evidence["accelerator_position"].value == 30


def test_slow_charge_uses_active_charge_and_an_explicit_indicator():
    tracker = tracker_for("slow_charge", "27")
    tracker.accept([sample("obc_current", 2, 0), sample("ac_charge_current_set", 16, 0)])
    assert tracker.active is None
    tracker.accept([sample("ac_connected", 1, 25), sample("battery_charge_state", 1, 25),
                    sample("obc_temperature_warning", 1, 25)])
    attempt, = tracker.finish()
    assert attempt.status == "SUPPORTED" and "过温" in attempt.stage


def test_pto_feedback_needs_an_observed_engagement_or_explicit_rejection():
    tracker = tracker_for("pto", "26")
    tracker.accept([sample("pto_request", 1, 0), sample("pto_feedback", 0, 0), sample("pto_output", 1, 0)])
    assert tracker.active is None
    tracker.accept([sample("pto_feedback", 1, 30)])
    attempt, = tracker.finish()
    assert attempt.status == "NOT_REPRODUCED" and attempt.evidence["pto_feedback"].value == 1
    tracker = tracker_for("pto", "27")
    tracker.accept([sample("pto_request", 1, 50), sample("pto_feedback", 0, 50), sample("tcu_shift", 2, 50)])
    attempt, = tracker.finish()
    assert attempt.status == "SUPPORTED" and "换挡错误" in attempt.stage
