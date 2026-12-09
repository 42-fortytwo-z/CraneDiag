"""Start the selected desktop edition with Windows' GUI Python launcher."""

import ctypes
import sys
from pathlib import Path


def main():
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        from cranediag.editions import EDITIONS, run_edition

        edition = EDITIONS[sys.argv.pop(1)]
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"CraneDiag.{edition.key}")
        return run_edition(edition)
    except Exception as error:
        ctypes.windll.user32.MessageBoxW(
            None, f"{error}\n\n请从完整的 CraneDiag 应用目录启动。",
            "CraneDiag 启动失败", 0x10,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
