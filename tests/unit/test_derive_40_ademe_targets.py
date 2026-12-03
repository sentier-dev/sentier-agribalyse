"""Unit tests for the wrong-geography part of
scripts/derive_40_ademe_targets.py (EVEA's list of 2026-11-26)."""

from __future__ import annotations

import importlib.util
import sys
from collections import namedtuple
from pathlib import Path

import openpyxl
import pytest

_SPEC = importlib.util.spec_from_file_location(
    "derive_40_ademe_targets",
    Path(__file__).resolve().parents[2] / "scripts" / "derive_40_ademe_targets.py",
)
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MOD
_SPEC.loader.exec_module(_MOD)

Activity = namedtuple("Activity", "name reference_product location")
COPY = "Biowaste {RoW}| market for | Cut-off, S - Copied from Ecoinvent U"
WO = "Biowaste {RoW}| market for biowaste | Cut-off, U"
HOLDS = "Biowaste {IN}| market for biowaste | Cut-off, U"
CLAIMS = "Biowaste {RoW}| market for biowaste | Cut-off, S"
OTHER = "Hard coal {RoW}| market for | Cut-off, S - Copied from Ecoinvent U"


def _catalog(*rows: Activity) -> dict[tuple, list]:
    out: dict[tuple, list] = {}
    for r in rows:
        out.setdefault((r.reference_product, r.location, r.name), []).append(r)
    return out


IN = Activity("market for biowaste", "biowaste", "IN")
ROW = Activity("market for biowaste", "biowaste", "RoW")
# the comment of such a copy repeats the wrong name; its process name is true
BLOCKS = [{"sp_name": COPY, "original_name": CLAIMS, "process_name": "market for biowaste IN"}]


def test_listed_copy_is_forced_onto_the_dataset_it_holds() -> None:
    entries, report = _MOD.geography_entries({COPY: HOLDS}, BLOCKS, _catalog(IN, ROW), {COPY: WO})
    assert report["forced"] == [COPY]
    by_source = {e["source"]["name"]: e for e in entries}
    # the name the export without ecoinvent carries, in both S and U forms
    assert WO in by_source and WO.replace("Cut-off, U", "Cut-off, S") in by_source
    assert COPY in by_source
    entry = by_source[WO]
    assert entry["target"] == {
        "name": "market for biowaste",
        "reference product": "biowaste",
        "location": "IN",
    }
    assert entry["forced"] is True
    assert all(e["target"]["location"] == "IN" for e in entries)


def test_dataset_that_is_not_what_the_copy_holds_is_reported_not_forced() -> None:
    cn = Activity("market for biowaste", "biowaste", "CN")
    listed = {COPY: HOLDS.replace("{IN}", "{CN}")}
    entries, report = _MOD.geography_entries(listed, BLOCKS, _catalog(IN, ROW, cn), {COPY: WO})
    assert entries == []
    assert report["forced"] == []
    assert "EVEA lists 'market for biowaste CN'" in report["identity_mismatch"][0]
    assert "the copy is 'market for biowaste IN'" in report["identity_mismatch"][0]


def test_copy_missing_from_the_export_or_the_catalog_is_reported() -> None:
    entries, report = _MOD.geography_entries(
        {COPY: HOLDS, OTHER: "Hard coal {JP}| market for hard coal | Cut-off, U"},
        BLOCKS,
        _catalog(ROW),
        {COPY: WO},
    )
    assert entries == []
    assert report["unresolved"] == [f"{COPY}: {HOLDS}"]
    assert report["not_in_export"] == [OTHER]


def test_name_shared_with_a_copy_outside_the_list_is_not_rewritten() -> None:
    twin = "Biowaste {RoW}| market for biowaste | Cut-off, S - Copied from Ecoinvent U"
    entries, report = _MOD.geography_entries(
        {COPY: HOLDS}, BLOCKS, _catalog(IN, ROW), {COPY: WO, twin: WO}
    )
    assert WO not in {e["source"]["name"] for e in entries}
    assert WO in report["shared_names_skipped"]


def test_two_listed_copies_may_share_a_name() -> None:
    twin = "Biowaste {RoW}| market for biowaste | Cut-off, S - Copied from Ecoinvent U"
    blocks = [*BLOCKS, {**BLOCKS[0], "sp_name": twin}]
    entries, report = _MOD.geography_entries(
        {COPY: HOLDS, twin: HOLDS}, blocks, _catalog(IN, ROW), {COPY: WO, twin: WO}
    )
    assert report["shared_names_skipped"] == []
    assert [e["source"]["name"] for e in entries].count(WO) == 1


def test_read_wrong_geography_sheet(tmp_path: Path) -> None:
    book = openpyxl.Workbook()
    book.active.title = "Adapted S"
    sheet = book.create_sheet("Wrong geo")
    sheet.append([None, "Name in AGB 32 and 40", None, "3.9.1", "3.11", "3.9.1", "3.11"])
    sheet.append([None, f" {COPY} ", "Others", "x", HOLDS, "RoW", "IN"])
    sheet.append([None, None, None, None, None, None, None])
    path = tmp_path / "geo.xlsx"
    book.save(path)
    assert _MOD.read_wrong_geography(path) == {COPY: HOLDS}


def test_workbook_without_the_sheet_is_refused(tmp_path: Path) -> None:
    book = openpyxl.Workbook()
    path = tmp_path / "geo.xlsx"
    book.save(path)
    with pytest.raises(ValueError, match="Wrong geo"):
        _MOD.read_wrong_geography(path)
