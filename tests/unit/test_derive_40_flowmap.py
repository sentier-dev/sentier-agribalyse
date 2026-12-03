"""Unit tests for the SimaPro-nomenclature rename phase of
scripts/derive_40_flowmap.py (EVEA's 2026-10-20 export carries SimaPro 10.3
substance names; ecoinvent 3.11 keeps the old ones)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "derive_40_flowmap",
    Path(__file__).resolve().parents[2] / "scripts" / "derive_40_flowmap.py",
)
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MOD
_SPEC.loader.exec_module(_MOD)


def _entry(
    name: str, context: list[str], location: str | None = None, comment: str = "Identical names"
) -> dict:
    e = {
        "comment": comment,
        "conversion_factor": 1.0,
        "source": {"context": context, "name": name, "unit": "m3"},
        "target": {
            "context": ["water", "unspecified"],
            "identifier": "2404b41a",
            "name": "Water",
            "unit": "m3",
        },
    }
    if location:
        e["location"] = location
    return e


class TestExtendWithRenames:
    def test_clones_every_context_of_the_old_name_under_the_new_name(self):
        kept = [
            _entry(
                "Water, IAI Area, EU27 & EFTA", ["Emissions to water", ""], "IAI Area, EU27 & EFTA"
            ),
            _entry(
                "Water, IAI Area, EU27 & EFTA",
                ["Emissions to water", "ocean"],
                "IAI Area, EU27 & EFTA",
            ),
            _entry("Other", ["Emissions to air", ""]),
        ]
        renames = {"Water, IAI Area, EU27 & EFTA": "Water, IAI Area, Western and Central Europe"}
        added = _MOD.extend_with_renames(kept, renames)
        assert [e["source"]["name"] for e in added] == [
            "Water, IAI Area, Western and Central Europe"
        ] * 2
        assert [e["source"]["context"] for e in added] == [
            ["Emissions to water", ""],
            ["Emissions to water", "ocean"],
        ]
        assert all(
            e["location"] == "IAI Area, EU27 & EFTA" for e in added
        )  # ecoinvent location, unchanged
        assert all(e["target"] == kept[0]["target"] for e in added)
        assert all(
            e["comment"].startswith("SimaPro nomenclature rename of 'Water, IAI Area, EU27 & EFTA'")
            for e in added
        )
        assert kept[0]["source"]["name"] == "Water, IAI Area, EU27 & EFTA"  # input untouched

    def test_no_op_when_old_name_has_no_entry_or_new_name_already_present(self):
        kept = [
            _entry("Thiocyanate, ion", ["Emissions to water", "ocean"]),
            _entry("Thiocyanic acid (-1 ion)", ["Emissions to water", "ocean"]),
        ]
        renames = {"Thiocyanate, ion": "Thiocyanic acid (-1 ion)", "Pyrethrin": "Pyrethrin II"}
        assert _MOD.extend_with_renames(kept, renames) == []

    def test_rename_table_file_has_the_expected_shape(self):
        table = _MOD.load_renames(
            Path(__file__).resolve().parents[2]
            / "source"
            / "agribalyse-4.0-simapro-substance-renames.json"
        )
        assert (
            table["Water, IAI Area, EU27 & EFTA"] == "Water, IAI Area, Western and Central Europe"
        )
        assert table["Thiocyanate, ion"] == "Thiocyanic acid (-1 ion)"
        assert len(table) == 19


class TestDescription:
    def test_description_counts_exclude_region_and_rename_clones(self):
        text = _MOD.describe(n_ported=4039, n_dropped=0, n_extended=310, n_renamed=23)
        assert "4039 ported" in text
        assert "0 dropped" in text
        assert "310 audit-driven" in text
        assert "23 SimaPro-10.3" in text

    def test_committed_flowmap_description_matches_its_entry_count(self):
        import json
        import re

        payload = json.loads(_MOD.OUT.read_text(encoding="utf-8"))
        text = payload["description"]
        counts = {
            key: int(re.search(rf"(\d+) {key}", text).group(1))
            for key in ("ported", "audit-driven", "SimaPro-10.3")
        }
        assert sum(counts.values()) == len(payload["update"]), (counts, len(payload["update"]))
