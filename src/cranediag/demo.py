from pathlib import Path

import can
import cantools

CASES = ("normal", "abnormal", "missing", "stale", "short")


def _databases(profile):
    return tuple(cantools.database.load_file(profile / name) for name in ("drive.dbc", "range.dbc"))


def _sample(case, drive, rex):
    for i in range(3 if case == "short" else 13):
        t = 1_700_000_000 + i * 0.2
        running = case == "normal" and i >= 3
        latched = case in ("abnormal", "missing") and i >= 6
        values = [("DEMO_Command", drive, 0, {"Request": 1, "Selector": 1, "SignedMux": -3})]
        if case != "stale" or i == 0:
            values.append(("DEMO_Feedback", rex, 1, {"Running": int(running), "Latch": int(latched)}))
        if case != "missing":
            values.append(("DEMO_Power", drive, 0, {"Reserve": 25 if case == "normal" else 12}))
        if i == 0:
            values.append(("DEMO_Ext", drive, 0, {"ExtendedTag": 77}))
        for name, db, ch, value in values:
            msg = db.get_message_by_name(name)
            yield can.Message(timestamp=t, channel=ch, arbitration_id=msg.frame_id,
                              is_extended_id=msg.is_extended_frame, data=msg.encode(value), check=True)
        if i == 0:
            yield can.Message(timestamp=t, channel=0, arbitration_id=0x777,
                              is_extended_id=False, data=[0], check=True)


def sample_frames(profile: Path, case: str):
    if case not in CASES:
        raise ValueError(f"未知 DEMO 样例：{case}")
    return _sample(case, *_databases(profile))


def generate(out: Path, profile: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    databases = _databases(profile)
    for case in CASES:
        frames = list(_sample(case, *databases))
        for ext in ("blf", "asc"):
            with can.Logger(out / f"{case}.{ext}") as writer:
                for frame in frames:
                    writer.on_message_received(frame)
