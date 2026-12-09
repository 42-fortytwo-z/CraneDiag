# Paired onedir candidate. Set CRANEDIAG_EDITION before building.
import os
import runpy
from pathlib import Path

root = Path(SPECPATH).resolve().parent
edition = os.environ["CRANEDIAG_EDITION"]
name = {"service": "CraneDiag-Service", "engineering": "CraneDiag-Engineering"}[edition]
assets = runpy.run_path(str(root / "packaging/bundle_data.py"))["datas"](root, edition=edition)
a = Analysis([str(root / "packaging" / f"{edition}.py")],
             pathex=[str(root / "src")], binaries=[], datas=assets,
             hiddenimports=["cranediag.desktop", "can.io.blf", "can.io.asc"],
             excludes=["PyQt5", "PyQt6", "tkinter", "pytest", "matplotlib"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, console=False,
          debug=False, strip=False, upx=False, icon=str(root / "src/cranediag/assets/cranediag.ico"))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=name)
