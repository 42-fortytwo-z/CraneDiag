"""Build a Windows desktop app directory with its own isolated Python runtime."""

import argparse
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from bundle_data import datas
from setup_offline import validate_lock

ROOT = Path(__file__).resolve().parents[1]
CACHE = shutil.ignore_patterns("__pycache__", "*.pyc", "site-packages")
PYTHON_FILES = ("python.exe", "pythonw.exe", "python3.dll", "python312.dll",
                "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt")


def copy_file(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def bundle_runtime(runtime, wheelhouse):
    python = Path(sys.base_prefix)
    runtime.mkdir()
    for name in PYTHON_FILES:
        copy_file(python / name, runtime / name)
    shutil.copytree(python / "Lib", runtime / "Lib", ignore=CACHE)
    shutil.copytree(python / "DLLs", runtime / "DLLs")
    (runtime / "python312._pth").write_text(
        "Lib\nDLLs\nLib/site-packages\n../app/src\n", encoding="ascii",
    )

    hashed = wheelhouse / "requirements-hashed.txt"
    validate_lock(ROOT / "requirements-gui.lock", hashed)
    env = {**os.environ, "PIP_CONFIG_FILE": os.devnull}
    subprocess.run(
        [sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check",
         "install", "--no-index", "--no-deps", "--no-compile", "--require-hashes",
         "--find-links", str(wheelhouse), "-r", str(hashed),
         "--target", str(runtime / "Lib/site-packages")],
        env=env, check=True,
    )


def bundle_app(app):
    source_root = ROOT / "src/cranediag"
    for source in source_root.rglob("*.py"):
        copy_file(source, app / source.relative_to(ROOT))
    for source, _ in datas(ROOT, edition="engineering"):
        path = Path(source)
        copy_file(path, app / path.relative_to(ROOT))
    service_icon = Path("src/cranediag/assets/cranediag-service.ico")
    copy_file(ROOT / service_icon, app / service_icon)
    copy_file(ROOT / "packaging/launch_desktop.pyw", app / "packaging/launch_desktop.pyw")


def build_launcher(output, *, service=False):
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    edition = "service" if service else "engineering"
    icon = ROOT / "src/cranediag/assets" / f"cranediag-{edition}.ico"
    filename = "CraneDiag-Service.exe" if service else "CraneDiag.exe"
    defines = ["/define:SERVICE"] if service else []
    subprocess.run(
        [str(csc), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001",
         "/reference:System.Windows.Forms.dll", f"/win32icon:{icon}", f"/out:{output / filename}",
         *defines, str(ROOT / "packaging/CraneDiagLauncher.cs")], check=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--wheelhouse", required=True, type=Path)
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or struct.calcsize("P") != 8:
        parser.error("Windows and Python 3.12 x64 are required.")
    output, wheelhouse = args.output.resolve(), args.wheelhouse.resolve(strict=True)
    output.mkdir(parents=True, exist_ok=False)
    bundle_runtime(output / "runtime", wheelhouse)
    bundle_app(output / "app")
    build_launcher(output)
    build_launcher(output, service=True)
    print(output / "CraneDiag.exe", flush=True)


if __name__ == "__main__":
    main()
