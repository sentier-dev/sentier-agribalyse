from __future__ import annotations

import json

import numpy as np
import openpyxl
import pandas as pd
import pytest

from bafu_background import (
    BiosphereBridgeFetcher,
    EfFactorTable,
    KeepList,
    MappingWorkbookReader,
    TargetKind,
    UnitFactor,
)
from bafu_background.bafu_source import BridgeMismatchError


def test_non_agri_reader_skips_two_header_rows(workbooks):
    lines = MappingWorkbookReader(workbooks[0]).read_non_agri()
    assert [line.line for line in lines] == [3, 4, 5]
    assert lines[0].target_kind is TargetKind.BAFU
    assert (lines[0].target_name, lines[0].target_location) == ("Steel, at plant", "RER")
    assert (lines[0].tech_grade, lines[0].geo_grade) == ("3", "2.5")
    assert lines[0].replaced_per_target is None
    assert (lines[1].replaced_per_target, lines[1].factor_unit) == (2.86, "kg")
    assert lines[2].target_kind is TargetKind.DUMMY and lines[2].target_name is None


def test_agri_reader_kinds_codes_and_factor(workbooks):
    lines = MappingWorkbookReader(workbooks[1]).read_agri()
    assert [line.target_kind for line in lines] == [
        TargetKind.AGRIBALYSE,
        TargetKind.BAFU,
        TargetKind.DUMMY,
        TargetKind.AGRIBALYSE,
        TargetKind.AGRIBALYSE,
    ]
    assert lines[0].replaced_code == "agribalyse-4.0::X1"
    assert lines[1].target_location == "MY"
    assert lines[3].replaced_code is None  # "kilogram" slipped into the code cell
    assert (lines[4].replaced_per_target, lines[4].factor_unit) == (5.3333, "m2")
    assert lines[4].comment == "53333 seedlings per hectare"


def test_complete_reader_reads_the_mapping_sheet(tmp_path):
    workbook = openpyxl.Workbook()
    workbook.active.title = "Notice"
    workbook.active.append([None, "Mapping AGB 4.0 x BAFU v0"])
    sheet = workbook.create_sheet("Mapping 041226")
    sheet.append(["Type of dataset", "Simapro name of Ecoinvent dataset", "Ecoinvent unit stated"])
    sheet.append(
        [
            "Other",
            "Urea {RER}| market for urea | Cut-off, S",
            "kilogram",
            "bafu-2026-v1",
            "Urea, as N, at regional storehouse",
            "RER",
            "kg",
            2.17,
            3,
            2.5,
            "as N",
        ]
    )
    sheet.append(
        [
            "Agricultural production",
            "Almond {US}| almond production | Cut-off, U",
            "kilogram",
            "Agribalyse 4.0",
            "Almond, at farm {FR} U",
            None,
            "kg",
            None,
            3,
            0,
            None,
        ]
    )
    sheet.append(["Agricultural production", "Agave {MX} U", "kilogram", None, "Dummy"])
    sheet.append(["Other", None])
    path = tmp_path / "complete.xlsx"
    workbook.save(path)

    lines = MappingWorkbookReader(path).read_complete()
    assert [line.line for line in lines] == [2, 3, 4]
    assert [line.target_kind for line in lines] == [
        TargetKind.BAFU,
        TargetKind.AGRIBALYSE,
        TargetKind.DUMMY,
    ]
    assert (lines[0].target_location, lines[0].replaced_per_target, lines[0].factor_unit) == (
        "RER",
        2.17,
        "kg",
    )
    assert (lines[0].tech_grade, lines[0].geo_grade, lines[0].comment) == ("3", "2.5", "as N")
    assert lines[1].target_location is None and lines[1].replaced_code is None
    assert lines[2].target_name is None


def test_complete_reader_needs_a_mapping_sheet(tmp_path):
    workbook = openpyxl.Workbook()
    path = tmp_path / "other.xlsx"
    workbook.save(path)
    with pytest.raises(ValueError, match="no sheet named 'Mapping"):
        MappingWorkbookReader(path).read_complete()


@pytest.mark.parametrize(
    ("source", "target", "expected"),
    [
        ("kilowatt hour", "kWh", 1.0),
        ("kilowatt hour", "MJ", 3.6),
        ("megajoule", "kilowatt hour", 1 / 3.6),
        ("hectare", "m2", 1e4),
        ("kilometer", "m", 1e3),
        ("unit", "p", 1.0),
        ("ton kilometer", "t*km", 1.0),
        ("kilogram", "cubic meter", None),
        ("kilogram", "furlong", None),
        (None, "kg", None),
    ],
)
def test_unit_factor(source, target, expected):
    found = UnitFactor().between(source, target)
    assert found == expected if expected is None else found == pytest.approx(expected)


def test_ef_factor_table_rules():
    biosphere = pd.DataFrame(
        {
            "bioflow_id": [1, 2, 3, 4, 5],
            "database": [
                "ecoinvent-3.11-biosphere",
                "ef",
                "biosphere3",
                "correction",
                "ecoinvent-3.11-biosphere",
            ],
            "code": ["eco-co2", "ef-ch4", "old", "ef-co2", "eco-gas"],
            "is_synthetic_correction": [False, False, False, True, False],
        }
    )
    bridge = {"eco-co2": ("ef-co2", 1.0), "eco-gas": ("ef-gas", 36.0)}
    factors = pd.DataFrame(
        {
            "method_id": ["climate", "climate", "climate", "energy"],
            "flow_code": ["ef-co2", "ef-ch4", "ef-ch4", "ef-gas"],
            "factor": [1.0, 20.0, 9.8, 1.0],
        }
    )
    table = EfFactorTable.build(biosphere, bridge, factors)
    matrix = table.matrix(np.array([5, 4, 3, 2, 1, 99]), ["climate", "energy", "absent"])
    assert matrix[:, 0].tolist() == [0.0, 0.0, 0.0, pytest.approx(29.8), 1.0, 0.0]
    assert matrix[:, 1].tolist() == [36.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    assert not matrix[:, 2].any()
    coverage = table.coverage().set_index("database")
    assert coverage.loc[
        "ecoinvent-3.11-biosphere", ["flows", "with_ef_code", "with_factor"]
    ].tolist() == [2, 2, 2]
    assert coverage.loc["correction", "with_ef_code"] == 0


class _Response:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None

    def read(self) -> bytes:
        return self._data


def test_bridge_fetcher_downloads_verifies_and_reuses(tmp_path):
    package = {
        "replace": [
            {"source": {"code": "a"}, "target": {"code": "A"}},
            {"source": {"code": "b"}, "target": {"code": "B"}, "conversion_factor": 9.41},
        ]
    }
    data = json.dumps(package).encode()
    calls = []

    def opener(request):
        calls.append(request.full_url)
        return _Response(data)

    sha = BiosphereBridgeFetcher._sha256(data)
    fetcher = BiosphereBridgeFetcher(path=tmp_path / "w" / "bridge.json", sha256=sha, opener=opener)
    assert fetcher.load() == {"a": ("A", 1.0), "b": ("B", 9.41)}
    assert fetcher.load() == {"a": ("A", 1.0), "b": ("B", 9.41)}
    assert len(calls) == 1 and fetcher.ref in calls[0]

    wrong = BiosphereBridgeFetcher(path=tmp_path / "x.json", sha256="0" * 64, opener=opener)
    with pytest.raises(BridgeMismatchError):
        wrong.load()
    assert not (tmp_path / "x.json").exists()


def test_keep_list_by_code_then_name_and_product(toy_system, tmp_path):
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["Brightway code", "name", "reference product", "unit", "Simapro category"])
    sheet.append(["agribalyse-4.0::a2", "whatever", "x", "kg", "Food"])
    sheet.append(["agribalyse-4.0::OLD", "wheat  at farm", "Wheat, at farm {FR} U", "kg", "Plant"])
    sheet.append(["agribalyse-4.0::GONE", "Unknown", "Unknown", "kg", None])
    path = tmp_path / "keep.xlsx"
    workbook.save(path)
    keep = KeepList(activities=toy_system.activities, foreground_database="agribalyse-4.0")
    kept, missing = keep.read(path)
    assert kept["position"].tolist() == [3, 2]
    assert kept["simapro_category"].tolist() == ["Food", "Plant"]
    assert missing == ["Unknown"]
    assert keep.everything()["position"].tolist() == [2, 3, 4]
