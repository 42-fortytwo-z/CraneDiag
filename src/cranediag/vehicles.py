"""Read-only fault workbook import and local catalogs for the 50T variants."""

import hashlib
import io
import json
import os
import posixpath
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from pydantic import BaseModel, ConfigDict

from .storage import atomic_write

VEHICLE_LABELS = {"26": "26 款 50T 增程", "27": "27 款 50T 增程"}
PRIMARY_SHEETS = {"26": "Sheet1", "27": "VCU"}
MAX_FILE = 16 * 1024**2
MAX_PART = 8 * 1024**2
CELL = re.compile(r"([A-Z]+)\d+")
VERTICAL_MERGE = re.compile(r"([A-Z]+)(\d+):\1(\d+)")


class Fault(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sheet: str
    row: int
    ecu: str
    description: str
    codes: tuple[str, ...]
    spn: str = ""
    fmi: str = ""
    enable: str = ""
    trigger: str = ""
    duration: str = ""
    recovery: str = ""
    recovery_duration: str = ""
    action: str = ""

    @property
    def has_code(self):
        return bool(self.spn or self.codes)

    @property
    def has_criteria(self):
        return any((self.enable, self.trigger, self.duration,
                    self.recovery, self.recovery_duration, self.action))


class Catalog(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    format: Literal[1] = 1
    vehicle: Literal["26", "27"]
    source: str
    sha256: str
    faults: tuple[Fault, ...]

    def j1939_index(self):
        pairs = defaultdict(list)
        for fault in self.faults:
            spn, fmi = fault.spn.strip(), fault.fmi.strip()
            if re.fullmatch(r"[0-9]{1,6}", spn) and re.fullmatch(r"[0-9]{1,2}", fmi):
                pair = int(spn), int(fmi)
                if pair[0] <= 0x7FFFF and pair[1] <= 0x1F:
                    pairs[pair].append(fault)
        return {pair: tuple(faults) for pair, faults in pairs.items()}


@dataclass(frozen=True)
class Layout:
    header: int
    marker: tuple[str, str]
    description: str
    codes: tuple[str, ...]
    enable: str = ""
    trigger: str = ""
    duration: str = ""
    recovery: str = ""
    recovery_duration: str = ""
    action: str = ""


VCU = Layout(3, ("D", "SPN"), "M", ("G", "H", "C"),
             enable="N", trigger="O", duration="P", recovery="BM", recovery_duration="BN", action="BO")
CONTROLLERS = {
    "BMS": Layout(2, ("C", "BMS内部唯一识别故障码"), "B", ("C", "E"),
                  trigger="L", duration="M", recovery="N", recovery_duration="O"),
    "MCU": Layout(2, ("J", "Entry Condition"), "B", ("D", "F", "C"),
                  enable="I", trigger="J", duration="K", recovery="M", recovery_duration="N", action="L"),
    "TCU": Layout(1, ("B", "TCU故障码"), "C", ("B",), trigger="F", action="D"),
    "油泵电机": Layout(1, ("F", "故障DTC"), "D", ("F", "B"),
                     trigger="G", duration="H", recovery="J", action="I"),
    "PDU": Layout(2, ("J", "Entry Condition"), "B", ("D", "F", "C"),
                  enable="I", trigger="J", duration="K", recovery="M", action="L"),
    "空压机ACM": Layout(2, ("K", "Entry Condition"), "B", ("D", "F", "C"),
                     enable="J", trigger="K", duration="L", recovery="N", recovery_duration="O", action="M"),
    "DCDC": Layout(2, ("G", "Entry Condition"), "E", ("B", "O", "P"),
                   enable="F", trigger="G", duration="H", recovery="J", recovery_duration="K", action="I"),
}


def _xml(archive, name):
    with archive.open(name) as part:
        raw = part.read(MAX_PART + 1)
    if len(raw) > MAX_PART:
        raise ValueError("工作簿内部文件超过 8 MiB")
    return ElementTree.fromstring(raw)


def _string(node):
    return "".join(t.text or "" for t in node.findall("{*}t") + node.findall("{*}r/{*}t"))


def _sheet_rows(sheet, shared):
    rows = {}
    for row in sheet.findall("{*}sheetData/{*}row"):
        cells = {}
        for cell in row.findall("{*}c"):
            match = CELL.fullmatch(cell.get("r", ""))
            if match is None or cell.get("t") == "e":
                continue
            value = cell.findtext("{*}v", "")
            kind = cell.get("t")
            if kind == "s" and value:
                value = shared[int(value)]
            elif kind == "inlineStr":
                inline = cell.find("{*}is")
                value = _string(inline) if inline is not None else ""
            if value.strip():
                cells[match[1]] = value
        if cells:
            rows[int(row.attrib["r"])] = cells
    for merged in sheet.findall("{*}mergeCells/{*}mergeCell"):
        span = VERTICAL_MERGE.fullmatch(merged.get("ref", ""))
        if span is None:
            continue
        column, start, end = span[1], int(span[2]), int(span[3])
        if end - start > 5000:
            raise ValueError("工作表合并单元格超过 5000 行")
        value = rows.get(start, {}).get(column)
        if value is not None:
            for number in range(start + 1, end + 1):
                if number in rows:
                    rows[number].setdefault(column, value)
    return rows


def _faults(name, rows, layout):
    column, marker = layout.marker
    if marker not in rows.get(layout.header, {}).get(column, ""):
        raise ValueError(f"{name} 的表头列与故障码模板不一致")
    if layout is VCU and (rows[3].get("F") != "FMI" or rows.get(1, {}).get("M") != "描述"
                          or rows.get(1, {}).get("O") != "触发条件"):
        raise ValueError(f"{name} 的表头列与故障码模板不一致")
    for number, row in rows.items():
        if number <= layout.header:
            continue
        description = row.get(layout.description, "")
        codes = tuple(dict.fromkeys(row[column] for column in layout.codes if column in row))
        spn, fmi = (row.get("D", ""), row.get("F", "")) if layout is VCU else ("", "")
        fault = Fault(
            sheet=name, row=number, ecu=(row.get("L") or "VCU") if layout is VCU else name,
            description=description, codes=codes, spn=spn, fmi=fmi,
            enable=row.get(layout.enable, ""), trigger=row.get(layout.trigger, ""),
            duration=row.get(layout.duration, ""), recovery=row.get(layout.recovery, ""),
            recovery_duration=row.get(layout.recovery_duration, ""), action=row.get(layout.action, ""),
        )
        if fault.has_code or (fault.description and fault.has_criteria):
            yield fault


def read_workbook(vehicle, source):
    primary = PRIMARY_SHEETS[vehicle]
    with source.open("rb") as file:
        workbook = file.read(MAX_FILE + 1)
    if len(workbook) > MAX_FILE:
        raise ValueError("工作簿超过 16 MiB")
    layouts = {primary: VCU}
    if vehicle == "27":
        layouts.update(CONTROLLERS)
    try:
        with ZipFile(io.BytesIO(workbook)) as archive:
            book = _xml(archive, "xl/workbook.xml")
            links = _xml(archive, "xl/_rels/workbook.xml.rels")
            targets = {node.attrib["Id"]: node.attrib["Target"] for node in links
                       if node.get("TargetMode") != "External"}
            sheets = {node.attrib["name"]: next(v for k, v in node.attrib.items() if k.endswith("}id"))
                      for node in book.findall("{*}sheets/{*}sheet")}
            if primary not in sheets or (vehicle == "26" and "VCU" in sheets):
                raise ValueError(f"该车型需要 {primary} 故障码工作表")
            shared = ([_string(node) for node in _xml(archive, "xl/sharedStrings.xml")]
                      if "xl/sharedStrings.xml" in archive.namelist() else [])
            faults = []
            for name, layout in layouts.items():
                if name not in sheets:
                    continue
                target = targets[sheets[name]]
                part = posixpath.normpath(target.lstrip("/") if target.startswith("/") else "xl/" + target)
                imported = list(_faults(name, _sheet_rows(_xml(archive, part), shared), layout))
                if name == primary and not any(fault.has_code for fault in imported):
                    raise ValueError(f"{primary} 没有可导入的故障码")
                faults.extend(imported)
    except (BadZipFile, ElementTree.ParseError, KeyError, IndexError, StopIteration, RuntimeError) as exc:
        raise ValueError("无法读取 XLSX 工作簿的故障码数据") from exc
    return Catalog(vehicle=vehicle, source=source.name, sha256=hashlib.sha256(workbook).hexdigest(),
                   faults=tuple(faults))


class VehicleStore:
    def __init__(self, root=None):
        local_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share")
        self.root = Path(root) if root is not None else local_data / "CraneDiag" / "vehicles"

    def path(self, vehicle):
        if vehicle not in VEHICLE_LABELS:
            raise ValueError("未知车型")
        return self.root / vehicle / "catalog.json"

    def load(self, vehicle):
        path = self.path(vehicle)
        try:
            with path.open("rb") as source:
                data = source.read(MAX_FILE + 1)
        except FileNotFoundError:
            return None
        if len(data) > MAX_FILE:
            raise ValueError("已保存的车型目录超过 16 MiB")
        catalog = Catalog.model_validate_json(data)
        if catalog.vehicle != vehicle:
            raise ValueError("已保存的故障码资料与当前车型不匹配")
        return catalog

    def import_workbook(self, vehicle, source):
        destination = self.path(vehicle)
        catalog = read_workbook(vehicle, Path(source))
        data = catalog.model_dump_json(indent=2) + "\n"
        if len(data.encode("utf-8")) > MAX_FILE:
            raise ValueError("导入的车型目录超过 16 MiB")
        destination.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(destination, data)
        return catalog

    def dbc_files(self, vehicle):
        try:
            names = json.loads(self.path(vehicle).with_name("dbc.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return ()
        if not isinstance(names, list) or len(names) > 16 or any(not isinstance(name, str) for name in names):
            raise ValueError("车型 DBC 文件配置无效。")
        files = tuple(Path(name) for name in names)
        if any(not file.is_absolute() or file.suffix.lower() != ".dbc" for file in files):
            raise ValueError("车型 DBC 配置需要绝对路径。")
        return files

    def set_dbc_files(self, vehicle, paths):
        target = self.path(vehicle).with_name("dbc.json")
        files = tuple(dict.fromkeys(Path(path).resolve(strict=True) for path in paths))
        if len(files) > 16 or any(file.suffix.lower() != ".dbc" or not file.is_file() for file in files):
            raise ValueError("请选择最多 16 个 DBC 文件。")
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(target, json.dumps([str(file) for file in files], ensure_ascii=False) + "\n")
