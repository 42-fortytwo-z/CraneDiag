"""Install the locked Windows dependencies using a local wheel directory."""

import argparse
import os
from pathlib import Path
import re
import struct
import subprocess
import sys

PIN = r"[A-Za-z0-9_.-]+==[A-Za-z0-9_.+!-]+"
HASHED_PIN = re.compile(rf"({PIN}) --hash=sha256:[0-9a-f]{{64}}")


def validate_lock(source, hashed):
    expected = source.read_text(encoding="utf-8").splitlines()
    lines = hashed.read_text(encoding="utf-8-sig").splitlines()
    validated = []
    for line in lines:
        match = HASHED_PIN.fullmatch(line)
        if match is None:
            raise ValueError("Offline requirements must contain only pinned packages and SHA-256 hashes.")
        validated.append(match[1])
    if not expected or validated != expected:
        raise ValueError("Offline requirements differ from requirements-gui.lock.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheelhouse", type=Path)
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or struct.calcsize("P") != 8:
        parser.error("Windows and Python 3.12 x64 are required.")
    try:
        wheelhouse = args.wheelhouse.resolve(strict=True)
        hashed = wheelhouse / "requirements-hashed.txt"
        validate_lock(Path(__file__).resolve().parents[1] / "requirements-gui.lock", hashed)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    pip = [sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check"]
    env = {**os.environ, "PIP_CONFIG_FILE": os.devnull}
    result = subprocess.run(
        [*pip, "install", "--no-index", "--no-deps", "--require-hashes",
         "--find-links", str(wheelhouse), "-r", str(hashed)],
        env=env, check=False,
    )
    if result.returncode != 0:
        return result.returncode
    return subprocess.run([*pip, "check"], env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
