"""Anchor the monotonic replay axis to the recording clock when it is available."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import re

import can

CHINA = timezone(timedelta(hours=8))
NSEC = 1_000_000_000
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
DAYS = "Mon Tue Wed Thu Fri Sat Sun".split()
MONTH_NUM = {m.lower(): i for i, m in enumerate(MONTHS, 1)}
MONTH_NUM.update({"mär": 3, "mai": 5, "okt": 10, "dez": 12})


def date_ns(text):
    """ASC dates without an explicit zone are local vehicle/recorder time (UTC+08)."""
    text = " ".join(text.strip().split())
    match = re.fullmatch(
        r"(?:\w+ )?(\w+) (\d{1,2}) (\d{1,2}):(\d\d):(\d\d)(?:[.,](\d{1,9}))?"
        r"(?: (AM|PM))? (\d{4})(?: (Z|UTC|[+-]\d\d:?\d\d))?", text, re.I)
    try:
        if match:
            name, day, hour, minute, second, fraction, ap, year, zone = match.groups()
            hour = int(hour)
            if ap:
                if not 1 <= hour <= 12:
                    return None
                hour = hour % 12 + (12 if ap.upper() == "PM" else 0)
            offset = CHINA
            if zone:
                offset = (timezone.utc if zone.upper() in ("UTC", "Z")
                          else datetime.strptime(zone, "%z").tzinfo)
            instant = datetime(int(year), MONTH_NUM[name.lower()], int(day), hour, int(minute),
                               int(second), tzinfo=offset)
            ns = int((fraction or "0").ljust(9, "0"))
        else:
            if not re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}[ T]\d", text):
                return None
            instant = datetime.fromisoformat(text.replace("/", "-"))
            if instant.tzinfo is None:
                instant = instant.replace(tzinfo=CHINA)
            ns = instant.microsecond * 1000
        if instant.year < 1990:
            return None
        delta = instant - EPOCH
        return (delta.days * 86400 + delta.seconds) * NSEC + ns
    except (KeyError, ValueError, OverflowError):
        return None


class AscLines:
    """Supply the optional header terminator so the ASC reader keeps the first record."""
    def __init__(self, stream):
        self.stream = stream
        self.iterator = self.lines()
        self.origin = None
        self.source = "relative"
        self.relative = False
        self.generation = 0

    def __iter__(self):
        return self.iterator

    def read(self, *args):
        return self.stream.read(*args)

    def close(self):
        self.stream.close()

    @property
    def closed(self):
        return self.stream.closed

    def lines(self):
        header = True
        for line in self.stream:
            if header:
                entry = line.strip()
                lower = entry.lower()
                if not entry or entry.startswith("//"):
                    continue
                if lower.startswith("date "):
                    self.origin = date_ns(entry[5:])
                    self.source = "ASC date"
                    continue
                if lower.startswith("base "):
                    self.relative = bool(re.search(r"timestamps\s+relative", lower))
                    yield lower + "\n"
                    continue
                header = False
                yield "internal events logged\n"
                if "internal events logged" in lower:
                    continue
            if line.lstrip().startswith(("B", "b")):
                marker = re.match(r"\s*begin\s+triggerblock\s+(.+)", line, re.I)
                if marker:
                    self.origin = date_ns(marker[1])
                    self.source = "ASC Begin Triggerblock"
                    self.generation += 1
                    continue
            yield line


@contextmanager
def reader_for(path):
    if path.suffix.lower() == ".asc":
        with path.open("r", encoding="utf-8-sig", errors="replace") as stream:
            lines = AscLines(stream)
            with can.ASCReader(lines) as reader:
                yield reader, lines
    else:
        with can.LogReader(path) as reader:
            yield reader, None


def display_time(origin, elapsed_ns):
    if origin is None or elapsed_ns is None:
        return None
    try:
        ms = (int(origin) + int(elapsed_ns) + 500_000) // 1_000_000
        instant = (EPOCH + timedelta(milliseconds=ms)).astimezone(CHINA)
        return instant.isoformat(timespec="milliseconds")
    except (ValueError, OverflowError):
        return None
