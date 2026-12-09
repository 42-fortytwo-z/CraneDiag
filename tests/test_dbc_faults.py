from cranediag.dm1 import inspect_faults
from cranediag.vehicles import VehicleStore
from test_dm1 import write_log


DBC = """VERSION ""
NS_ :
BS_:
BU_: ECU
BO_ 256 TestFault: 8 ECU
 SG_ Drive_FaultLevel : 0|2@1+ (1,0) [0|3] "" ECU
 SG_ Drive_Ready : 2|1@1+ (1,0) [0|1] "" ECU
VAL_ 256 Drive_FaultLevel 0 "正常" 1 "一级故障" 2 "二级故障" 3 "无效" ;
VAL_ 256 Drive_Ready 0 "未就绪" 1 "就绪" ;
"""


def test_automatic_scan_applies_only_configured_dbc_fault_values(tmp_path):
    dbc = tmp_path / "device.dbc"
    captured = tmp_path / "faults.blf"
    # write_log writes extended identifiers, so use an extended DBC identifier.
    dbc.write_text(DBC.replace("256", str(0x80000100)), encoding="utf-8")
    write_log(captured, [(0, 0, (0x100, "00 00 00 00 00 00 00 00")),
                         (10, 0, (0x100, "05 00 00 00 00 00 00 00")),
                         (20, 0, (0x100, "03 00 00 00 00 00 00 00")),
                         (30, 0, (0x100, "01 00 00 00 00 00 00 00"))])
    store = VehicleStore(tmp_path / "vehicles")
    store.set_dbc_files("27", [dbc])
    assert store.dbc_files("26") == ()
    data = inspect_faults(captured, dbc_files=store.dbc_files("27"))["dbc_faults"]
    group, = data["groups"]
    assert (group["signal"], group["value"], group["state"], group["reports"]) == (
        "Drive_FaultLevel", 1, "一级故障", 2,
    )
    assert group["first"]["frame_sequences"] == [2] and group["last"]["frame_sequences"] == [4]
    assert data["files"][0]["name"] == dbc.name


def test_conflicting_dbc_layout_has_no_fault_conclusion(tmp_path):
    a, b = tmp_path / "a.dbc", tmp_path / "b.dbc"
    original = DBC.replace("256", str(0x80000100))
    a.write_text(original, encoding="utf-8")
    b.write_text(original.replace("0|2", "4|2"), encoding="utf-8")
    log = tmp_path / "conflict.blf"
    write_log(log, [(0, 0, (0x100, "01 00 00 00 00 00 00 00"))])
    section = inspect_faults(log, dbc_files=(a, b))["dbc_faults"]
    assert section["groups"] == []
    assert section["ambiguous_frames"] == 1
