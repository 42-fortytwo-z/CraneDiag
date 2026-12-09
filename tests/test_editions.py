import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from cranediag.desktop import MainWindow  # noqa: E402
from cranediag.editions import ENGINEERING, SERVICE  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_service_reduces_surface_not_engine(app):
    w = MainWindow(ROOT / "profiles/demo", edition=SERVICE)
    assert set(w.navigation) == {"overview", "evidence", "report"}
    assert w.tabs.indexOf(w.frames) == -1
    assert w.tabs.indexOf(w.graph_tab) == -1
    assert w.log_path.isEnabled()
    assert w.version.isHidden()
    w.close()
    d = MainWindow(ROOT / "profiles/demo", edition=ENGINEERING)
    assert {"frames", "signals"} <= set(d.navigation)
    assert d.tabs.indexOf(d.frame_workspace) >= 0
    d.close()


def test_theme_persists_per_edition_and_changes_chart(app, tmp_path):
    service_settings = QSettings(str(tmp_path / "service.ini"), QSettings.Format.IniFormat)
    engineer_settings = QSettings(str(tmp_path / "engineering.ini"), QSettings.Format.IniFormat)
    w = MainWindow(ROOT / "profiles/demo", edition=SERVICE, settings=service_settings)
    assert w.theme_name == "light"
    w.theme_button.click()
    assert w.theme_name == "dark"
    assert service_settings.value("theme") == "dark"
    w.close()
    w = MainWindow(ROOT / "profiles/demo", edition=SERVICE, settings=service_settings)
    assert w.theme_name == "dark"
    w.close()
    d = MainWindow(ROOT / "profiles/demo", edition=ENGINEERING, settings=engineer_settings)
    assert d.theme_name == "light"
    old = d.graph.backgroundBrush().color().name()
    d.theme_button.click()
    assert d.graph.backgroundBrush().color().name() != old
    d.close()

def test_both_editions_have_multiresolution_brand_and_action_icons(app):
    from PySide6.QtCore import QSize

    for edition in (SERVICE, ENGINEERING):
        w = MainWindow(ROOT / "profiles/demo", edition=edition)
        try:
            assert {size.width() for size in w.windowIcon().availableSizes()} >= {16, 32, 48, 256}
            assert all(not button.icon().isNull() for button in (w.pick_log, w.demo_button, w.save_button))
            size = QSize(18, 18)
            light = w.theme_button.icon().pixmap(size).toImage()
            w.toggle_theme()
            assert w.theme_button.icon().pixmap(size).toImage() != light
        finally:
            w.close()

def test_release_data_allowlist():
    import runpy
    bundle = runpy.run_path(str(ROOT / "packaging/bundle_data.py"))
    files = [Path(source).relative_to(ROOT).as_posix() for source, _ in bundle["datas"](ROOT)]
    assert len(files) == 12
    assert "examples/traces/abnormal.blf" in files
    assert all(name.startswith(("profiles/demo/", "src/cranediag/schemas/"))
               or name in {"examples/traces/abnormal.blf", "src/cranediag/assets/cranediag.ico"} for name in files)
    engineering = [Path(source).relative_to(ROOT).as_posix()
                   for source, _ in bundle["datas"](ROOT, edition="engineering")]
    assert set(engineering) - set(files) == {
        "profiles/demo/timing.json", "profiles/demo/rules/demo-suite.yaml", "profiles/demo/rules/run-demo.yaml",
    }


def test_fixed_edition_launcher_from_unrelated_directory(tmp_path):
    import subprocess
    import sys

    for edition in ("service", "engineering"):
        out = tmp_path / edition / "报告目录"
        proc = subprocess.run(
            [sys.executable, str(ROOT / "packaging" / f"{edition}.py"),
             "--smoke-report", str(out)], cwd=tmp_path, capture_output=True,
            text=True, timeout=25,
        )
        assert proc.returncode == 0, proc.stderr
        assert (out / "report.json").exists()

def test_binary_chart_does_not_invent_intermediate_values():
    from cranediag.desktop import chart_series

    x, y = chart_series([(0, 0), (200, 1), (1000, 0)], 350, hold=True)
    assert x == [0, 200, 200, 1000, 1000]
    assert y[:3] == [0, 0, 1] and y[3] != y[3] and y[4] == 0
