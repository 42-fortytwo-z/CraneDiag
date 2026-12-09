"""Create Windows shortcuts to the GUI Python interpreter in the local venv."""

import argparse
import ctypes
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAKE_LINKS = r"""
$ErrorActionPreference = 'Stop'
$root = $env:CRANEDIAG_SHORTCUT_ROOT
$destination = $env:CRANEDIAG_SHORTCUT_DESTINATION
$shell = New-Object -ComObject WScript.Shell
foreach ($edition in 'Engineering', 'Service') {
    $link = $shell.CreateShortcut((Join-Path $destination "Start-CraneDiag-$edition.lnk"))
    $link.TargetPath = Join-Path $root '.venv\Scripts\pythonw.exe'
    $entry = Join-Path $root 'packaging\launch_desktop.pyw'
    $key = $edition.ToLowerInvariant()
    $link.Arguments = '-B "' + $entry + '" ' + $key
    $link.WorkingDirectory = $root
    $link.IconLocation = (Join-Path $root "src\cranediag\assets\cranediag-$key.ico") + ',0'
    $link.Description = "CraneDiag $edition"
    $link.Save()
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT)
    args = parser.parse_args()
    pythonw = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.is_file():
        parser.exit(1, "Missing .venv/Scripts/pythonw.exe. Run Setup-CraneDiag.cmd first.\n")
    destination = args.out.resolve()
    if not destination.is_dir():
        parser.exit(1, f"Shortcut directory does not exist: {destination}\n")
    for edition in ("engineering", "service"):
        icon = ROOT / "src/cranediag/assets" / f"cranediag-{edition}.ico"
        if not icon.is_file():
            parser.exit(1, f"Missing shortcut icon: {icon}\n")
    env = {
        **os.environ, "CRANEDIAG_SHORTCUT_ROOT": str(ROOT),
        "CRANEDIAG_SHORTCUT_DESTINATION": str(destination),
    }
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", MAKE_LINKS],
                   env=env, check=True)
    for edition in ("Engineering", "Service"):
        path = destination / f"Start-CraneDiag-{edition}.lnk"
        ctypes.windll.shell32.SHChangeNotify(0x00002000, 0x0005, ctypes.c_wchar_p(str(path)), None)


if __name__ == "__main__":
    main()
