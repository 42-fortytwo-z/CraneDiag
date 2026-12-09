"""Fixed desktop editions; only synthetic resources exist in M2."""
from dataclasses import dataclass
from pathlib import Path
import argparse
import sys


@dataclass(frozen=True, slots=True)
class Edition:
    key: str
    title: str
    engineering: bool


SERVICE = Edition("service", "售后版", False)
ENGINEERING = Edition("engineering", "研发版", True)
EDITIONS = {v.key: v for v in (SERVICE, ENGINEERING)}


def resource_root():
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)  # PyInstaller bundle resource directory.
    return Path(__file__).resolve().parents[2]


def run_edition(edition):
    from .desktop import launch

    parser = argparse.ArgumentParser(description=f"CraneDiag {edition.title}")
    parser.add_argument("--smoke-report", type=Path)
    args = parser.parse_args()
    return launch(resource_root() / "profiles/demo", edition=edition, smoke_report=args.smoke_report)
