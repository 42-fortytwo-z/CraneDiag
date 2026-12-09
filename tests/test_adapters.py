from pathlib import Path

import pytest

from cranediag.adapters.dbc import DbcDecoder
from cranediag.adapters.file import FileSource
from cranediag.profile import load

ROOT = Path(__file__).resolve().parents[1]

@pytest.mark.parametrize("extension", ["blf", "asc"])
def test_shared_identifier_and_signed_multiplexing(extension):
    cfg = load(ROOT / "profiles/demo")
    channels, messages = cfg[1:3]
    d = DbcDecoder(messages)
    source = FileSource(ROOT / "examples/traces" / f"abnormal.{extension}")
    decoded = [(f, d.decode(channels[f.channel], f)) for f in source.frames()]
    first = [(f, result) for f, result in decoded if f.t_ns == 0 and result[0] == "valid"]
    command = next((f, v) for f, (_, m, v, _) in first if m.name == "DEMO_Command")
    feedback = next((f, v) for f, (_, m, v, _) in first if m.name == "DEMO_Feedback")
    ext = next((f, v) for f, (_, m, v, _) in first if m.name == "DEMO_Ext")
    reserve = next(v for _, (_, m, v, _) in first if m.name == "DEMO_Power")
    assert command[0].arbitration_id == feedback[0].arbitration_id == ext[0].arbitration_id
    assert command[0].channel != feedback[0].channel
    assert not command[0].is_extended_id and ext[0].is_extended_id
    assert command[1]["SignedMux"] == -3
    assert feedback[1] == {"Running": 0, "Latch": 0}
    assert ext[1]["ExtendedTag"] == 77
    assert reserve["Reserve"] == 12

def test_schema_copies_are_identical():
    for f in (ROOT / "contracts/v1").glob("*.schema.json"):
        assert f.read_bytes() == (ROOT / "src/cranediag/schemas" / f.name).read_bytes()
