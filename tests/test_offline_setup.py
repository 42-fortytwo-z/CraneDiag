from pathlib import Path
import runpy

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_offline_lock_rejects_unpinned_entries_or_network_sources(tmp_path):
    parse = runpy.run_path(str(ROOT / "packaging/setup_offline.py"))["validate_lock"]
    source = tmp_path / "requirements-gui.lock"
    source.write_text("python-can==4.6.1\nPySide6==6.10.1\n", encoding="utf-8")
    pinned = tmp_path / "requirements-hashed.txt"
    digest = "a" * 64
    fixed = f"python-can==4.6.1 --hash=sha256:{digest}\nPySide6==6.10.1 --hash=sha256:{digest}\n"
    pinned.write_text(fixed, encoding="utf-8")
    parse(source, pinned)
    for invalid in (fixed.replace("4.6.1", "4.5.0"), fixed.replace(" --hash", " --index-url bad --hash", 1),
                    fixed + "--extra-index-url bad\n", fixed.splitlines()[0]):
        pinned.write_text(invalid, encoding="utf-8")
        with pytest.raises(ValueError):
            parse(source, pinned)
