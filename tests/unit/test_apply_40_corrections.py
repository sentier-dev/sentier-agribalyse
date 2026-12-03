"""Unit tests for scripts/apply_40_corrections.py: apply ADEME / EVEA's
correction sheet (renames and deleted flows) to a local AGB 4.0 SimaPro
export."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import openpyxl
import pytest

_SPEC = importlib.util.spec_from_file_location(
    "apply_40_corrections",
    Path(__file__).resolve().parents[2] / "scripts" / "apply_40_corrections.py",
)
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MOD
_SPEC.loader.exec_module(_MOD)

HEADER = ["{SimaPro 10.2.0.3}", "{processes}", "{CSV separator: Semicolon}", ""]
GIN_OLD = "Gin | Pack proxy | Chilled at consumer | at consumer {FR} [Ciqual code: 1002] U"
GIN_NEW = "Gin | Pack proxy | No preparation | at consumer {FR} [Ciqual code: 1002] U"
GIN_SHOP = "Gin | Pack proxy | at supermarket {FR} U"
SHRIMP_OLD = "Shrimp, raw | Chilled | Pack proxy | at distribution {FR} U"
SHRIMP_NEW = "Shrimp, farmed, raw | Chilled | Pack proxy | at distribution {FR} U"
SHRIMP_SHOP = "Shrimp, raw | Chilled | Pack proxy | at supermarket {FR} U"
VEAL = "Veal, conventional, National average, at farm {FR} U"
POWER = "Electricity, low voltage {FR}| market | Cut-off, U"
# the real export ends the comment with SimaPro's \x7f line-break marker
COOLING = f"{POWER};kWh;0,0777;Undefined;0;0;0;Cooling at consumer\x7f"


def _process(identifier: str, product: str, refs: tuple[str, ...] = ()) -> list[str]:
    return [
        "Process",
        "",
        "Process identifier",
        identifier,
        "",
        "Products",
        f"{product};kg;1;100;Compost;Agricultural\\Food;",
        "",
        "Materials/fuels",
        *refs,
        "",
        "Emissions to air",
        "Carbon dioxide, fossil;;kg;1;Undefined;0;0;0;",
        "",
        "End",
        "",
    ]


def _ref(name: str, comment: str = "") -> str:
    return f"{name};kg;1;Undefined;0;0;0;{comment}"


def _write(path: Path, lines: list[str]) -> None:
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("latin-1"))


def _lines(path: Path) -> list[str]:
    return path.read_bytes().decode("latin-1").split("\r\n")


@pytest.fixture
def export(tmp_path: Path) -> Path:
    path = tmp_path / "export.CSV"
    _write(
        path,
        HEADER
        + _process("ID1", GIN_OLD, (_ref(GIN_SHOP, "Modelled parameters"), COOLING))
        + _process("ID2", GIN_SHOP, (COOLING,))
        + _process("ID3", SHRIMP_OLD)
        + _process("ID4", SHRIMP_SHOP, (_ref(SHRIMP_OLD),))
        + _process("ID5", "veal, conventional, national average, at farm {FR} U"),
    )
    return path


CORRECTIONS = (
    _MOD.Correction("1 flow deleted + LCI name changed", GIN_OLD, GIN_NEW),
    _MOD.Correction("LCI name changed", SHRIMP_OLD, SHRIMP_NEW),
)


def test_rename_rewrites_definition_and_references(export: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.CSV"
    _MOD.apply_corrections(export, out, CORRECTIONS)
    text = "\r\n".join(_lines(out))
    assert SHRIMP_OLD not in text
    assert text.count(SHRIMP_NEW) == 2  # one definition, one reference
    assert GIN_OLD not in text
    assert f"{GIN_NEW};kg;1;100;Compost" in text


def test_deleted_flow_is_the_cooling_row_of_the_corrected_block_only(
    export: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out.CSV"
    _MOD.apply_corrections(export, out, CORRECTIONS)
    lines = _lines(out)
    # the supermarket stage keeps its own cooling row, the consumer stage loses it
    assert lines.count(COOLING) == 1
    gin = lines.index(f"{GIN_NEW};kg;1;100;Compost;Agricultural\\Food;")
    assert lines[gin + 2 : gin + 5] == [
        "Materials/fuels",
        _ref(GIN_SHOP, "Modelled parameters"),
        "",
    ]


def test_untouched_blocks_and_layout_are_byte_identical(export: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.CSV"
    _MOD.apply_corrections(export, out, ())
    assert out.read_bytes() == export.read_bytes()


def test_report_counts_each_correction(export: Path, tmp_path: Path) -> None:
    report = _MOD.apply_corrections(export, tmp_path / "out.CSV", CORRECTIONS)
    by_name = {row["lci"]: row for row in report["corrections"]}
    assert by_name[GIN_OLD] == {
        "lci": GIN_OLD,
        "kind": "1 flow deleted + LCI name changed",
        "status": "applied",
        "definitions_renamed": 1,
        "references_renamed": 0,
        "flows_deleted": 1,
        "amounts_changed": 0,
    }
    assert by_name[SHRIMP_OLD]["references_renamed"] == 1
    assert report["ok"] is True


def test_second_run_changes_nothing_and_says_so(export: Path, tmp_path: Path) -> None:
    once, twice = tmp_path / "once.CSV", tmp_path / "twice.CSV"
    _MOD.apply_corrections(export, once, CORRECTIONS)
    report = _MOD.apply_corrections(once, twice, CORRECTIONS)
    assert twice.read_bytes() == once.read_bytes()
    assert {row["status"] for row in report["corrections"]} == {"already applied"}
    assert report["ok"] is True


def test_in_place_application(export: Path) -> None:
    _MOD.apply_corrections(export, export, CORRECTIONS)
    assert GIN_OLD not in "\r\n".join(_lines(export))


def test_unknown_lci_is_reported_and_fails(export: Path, tmp_path: Path) -> None:
    missing = _MOD.Correction("LCI name changed", "Nothing {FR} U", "Something {FR} U")
    report = _MOD.apply_corrections(export, tmp_path / "out.CSV", (missing,))
    assert report["corrections"][0]["status"] == "not found"
    assert report["ok"] is False


def test_rename_onto_an_existing_other_process_is_refused(export: Path, tmp_path: Path) -> None:
    clash = _MOD.Correction("LCI name changed", SHRIMP_OLD, GIN_SHOP)
    with pytest.raises(ValueError, match="already defined"):
        _MOD.apply_corrections(export, tmp_path / "out.CSV", (clash,))


def test_quantity_change_without_detail_is_left_alone_and_reported(
    export: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out.CSV"
    veal = _MOD.Correction("Quantity of 1 flow changed", VEAL, None)
    report = _MOD.apply_corrections(export, out, (veal,), details=())
    assert out.read_bytes() == export.read_bytes()
    # found despite the case difference between the sheet and the export
    assert report["corrections"][0]["status"] == "not applied: sheet gives no flow or amount"
    assert report["ok"] is True
    assert report["pending"] == [VEAL]


def test_flow_deletion_that_finds_no_cooling_row_fails(tmp_path: Path) -> None:
    path = tmp_path / "export.CSV"
    _write(path, HEADER + _process("ID1", GIN_OLD, (_ref(GIN_SHOP),)))
    report = _MOD.apply_corrections(path, tmp_path / "out.CSV", CORRECTIONS[:1])
    assert report["corrections"][0]["status"] == "renamed, flow to delete not found"
    assert report["ok"] is False


def test_read_corrections_from_the_sheet(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([None, None, None])
    ws.append(["Correction made", "LCI concerned", "NCI new name"])
    ws.append(["Quantity of 1 flow changed", VEAL, " "])
    ws.append(["1 flow deleted + LCI name changed", GIN_OLD, GIN_NEW])
    ws.append(["LCI name changed", f" {SHRIMP_OLD} ", SHRIMP_NEW])
    path = tmp_path / "corrections.xlsx"
    wb.save(path)
    assert _MOD.read_corrections(path) == (
        _MOD.Correction("Quantity of 1 flow changed", VEAL, None),
        _MOD.Correction("1 flow deleted + LCI name changed", GIN_OLD, GIN_NEW),
        _MOD.Correction("LCI name changed", SHRIMP_OLD, SHRIMP_NEW),
    )


def test_sheet_with_an_unknown_kind_is_refused(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Correction made", "LCI concerned", "NCI new name"])
    ws.append(["Allocation changed", GIN_OLD, None])
    path = tmp_path / "corrections.xlsx"
    wb.save(path)
    with pytest.raises(ValueError, match="Allocation changed"):
        _MOD.read_corrections(path)


CALF = "Beef cattle, calf for fattening, lowland {FR} U"
CALF_ROW = f"{CALF};kg;404,0;Lognormal;1,533;0;0;Living input. Calf of 48 kg.\x7f"
FEED_ROW = "Calf feed {FR} U;kg;94479,8085;Lognormal;1,05407;0;0;Compound feedstuff"
VEAL_FIX = _MOD.Correction("Quantity of 1 flow changed", VEAL, None)
VEAL_DETAIL = (_MOD.QuantityDetail(VEAL, "Beef cattle, calf for fattening,", 48),)


@pytest.fixture
def veal_export(tmp_path: Path) -> Path:
    path = tmp_path / "veal.CSV"
    lower = "veal, conventional, national average, at farm {FR} U"
    _write(
        path,
        HEADER
        + _process("ID5", lower, (CALF_ROW, FEED_ROW))
        + _process("ID6", "Other veal {FR} U", (CALF_ROW,)),
    )
    return path


def test_quantity_change_with_detail_multiplies_that_flow_only(
    veal_export: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out.CSV"
    report = _MOD.apply_corrections(veal_export, out, (VEAL_FIX,), details=VEAL_DETAIL)
    lines = _lines(out)
    fixed = f"{CALF};kg;404,0*48;Undefined;0;0;0;Living input. Calf of 48 kg.\x7f"
    assert lines.count(fixed) == 1
    assert lines.count(CALF_ROW) == 1  # the other veal LCI keeps its amount
    assert lines.count(FEED_ROW) == 1
    row = report["corrections"][0]
    assert (row["status"], row["amounts_changed"]) == ("applied", 1)
    assert report["ok"] is True and report["pending"] == []


def test_quantity_change_is_not_applied_twice(veal_export: Path, tmp_path: Path) -> None:
    once, twice = tmp_path / "once.CSV", tmp_path / "twice.CSV"
    _MOD.apply_corrections(veal_export, once, (VEAL_FIX,), details=VEAL_DETAIL)
    report = _MOD.apply_corrections(once, twice, (VEAL_FIX,), details=VEAL_DETAIL)
    assert twice.read_bytes() == once.read_bytes()
    assert report["corrections"][0]["status"] == "already applied"


def test_quantity_change_whose_flow_is_missing_fails(export: Path, tmp_path: Path) -> None:
    report = _MOD.apply_corrections(export, tmp_path / "out.CSV", (VEAL_FIX,), details=VEAL_DETAIL)
    assert report["corrections"][0]["status"] == "flow to change not found"
    assert report["ok"] is False


def test_recorded_veal_detail_is_evea_factor_48() -> None:
    (detail,) = _MOD.QUANTITY_DETAILS
    assert detail.factor == 48
    assert detail.lci.startswith("Veal, conventional, fattening system, calves from lowland")
