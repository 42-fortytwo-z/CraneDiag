from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

import pytest

from cranediag.vehicles import Catalog, Fault, VehicleStore, read_workbook


def workbook(path, sheets, merges=None):
    book = Element("workbook", {"xmlns:r": "urn:relationships"})
    sheet_list = SubElement(book, "sheets")
    rels = Element("Relationships")
    with ZipFile(path, "w") as archive:
        for number, (name, rows) in enumerate(sheets.items(), 1):
            sheet_id, target = f"rId{number}", f"worksheets/sheet{number}.xml"
            SubElement(sheet_list, "sheet", {"name": name, "r:id": sheet_id})
            SubElement(rels, "Relationship", {"Id": sheet_id, "Target": target})
            root = Element("worksheet")
            data = SubElement(root, "sheetData")
            for index, fields in rows.items():
                row = SubElement(data, "row", {"r": str(index)})
                for column, value in fields.items():
                    cell = SubElement(row, "c", {"r": f"{column}{index}", "t": "inlineStr"})
                    SubElement(SubElement(cell, "is"), "t").text = value
            if merges and name in merges:
                merged_cells = SubElement(root, "mergeCells")
                for ref in merges[name]:
                    SubElement(merged_cells, "mergeCell", {"ref": ref})
            archive.writestr(f"xl/{target}", tostring(root))
        archive.writestr("xl/workbook.xml", tostring(book))
        archive.writestr("xl/_rels/workbook.xml.rels", tostring(rels))
    return path


def test_merged_names_and_recovery_are_kept_for_each_distinct_code(tmp_path):
    sheets = {
        "VCU": {
            1: {"M": "描述", "O": "触发条件"},
            3: {"D": "SPN", "F": "FMI"},
            4: {"D": "520203", "F": "9"},
            5: {"M": "已记录触发条件的条目", "O": "样例触发"},
        },
        "BMS": {
            2: {"C": "BMS内部唯一识别故障码"},
            3: {"B": "样例名称", "C": "1", "L": "条件 1", "N": "解除条件"},
            4: {"C": "2", "L": "条件 2"},
        },
    }
    coded, criteria_only, first, second = read_workbook(
        "27", workbook(tmp_path / "merged.xlsx", sheets, {"BMS": ["B3:B4", "N3:N4"]}),
    ).faults
    assert (coded.spn, coded.description) == ("520203", "")
    assert (criteria_only.codes, criteria_only.trigger) == ((), "样例触发")
    assert (first.codes, second.codes) == (("1",), ("2",))
    assert (second.row, second.description, second.trigger, second.recovery) == (
        4, "样例名称", "条件 2", "解除条件",
    )


def vehicle_book(path, key, description, *, bms=False):
    source = "Sheet1" if key == "26" else "VCU"
    rows = {
        1: {"A": "序号", "D": "J1939故障码", "M": "描述", "O": "触发条件"},
        3: {"D": "SPN", "F": "FMI"},
        4: {"A": "8", "D": "520203", "F": "9", "H": "D00B08", "M": description,
            "N": "状态有效", "O": "通讯中断\n等待确认", "P": "20 次", "BM": "通讯恢复", "BN": "TBD"},
    }
    sheets = {source: rows}
    if bms:
        sheets["BMS"] = {
            2: {"A": "序号", "B": "故障名称", "C": "BMS内部唯一识别故障码"},
            3: {"A": "1", "B": "样例 BMS", "C": "006", "L": "样例条件", "M": "5000"},
        }
    return workbook(path, sheets)


def test_import_keeps_variant_codes_and_criteria_isolated(tmp_path):
    older = vehicle_book(tmp_path / "26.xlsx", "26", "26 样例")
    newer = vehicle_book(tmp_path / "27.xlsx", "27", "27 样例", bms=True)
    snapshot = older.read_bytes()
    store = VehicleStore(tmp_path / "local")
    assert store.load("26") is None
    store.import_workbook("26", older)
    store.import_workbook("27", newer)
    reopened = VehicleStore(tmp_path / "local")
    first, = reopened.load("26").faults
    second, bms = reopened.load("27").faults
    assert (first.spn, first.fmi, first.description, first.sheet, first.row) == (
        "520203", "9", "26 样例", "Sheet1", 4,
    )
    assert (first.enable, first.trigger, first.duration, first.recovery, first.recovery_duration) == (
        "状态有效", "通讯中断\n等待确认", "20 次", "通讯恢复", "TBD",
    )
    assert (second.spn, second.description, second.sheet) == ("520203", "27 样例", "VCU")
    assert (bms.ecu, bms.codes, bms.trigger, bms.duration) == ("BMS", ("006",), "样例条件", "5000")
    assert older.read_bytes() == snapshot
    with pytest.raises(ValueError, match="Sheet1"):
        store.import_workbook("26", newer)
    assert reopened.load("26").faults == (first,)
    assert reopened.load("27").faults == (second, bms)


def test_j1939_catalog_index_retains_duplicates_and_requires_valid_pairs():
    def fault(row, spn, fmi):
        return Fault(sheet="VCU", row=row, ecu="VCU", description="样例", codes=(), spn=spn, fmi=fmi)

    first, duplicate = fault(4, " 520203 ", "09"), fault(5, "520203", "9")
    other_fmi = fault(6, "520203", "7")
    invalid = (fault(7, "520203", ""), fault(8, "520203", "32"), fault(9, "524288", "9"),
               fault(10, "520203", "7/9"), fault(11, "", "9"))
    catalog = Catalog(vehicle="27", source="test.xlsx", sha256="test",
                      faults=(first, duplicate, other_fmi, *invalid))
    assert catalog.j1939_index() == {(520203, 9): (first, duplicate), (520203, 7): (other_fmi,)}
