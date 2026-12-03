"""Guards for scripts/review_40_residuals.py and the curated-overrides file
it regenerates: hand-curated pins must survive a regeneration (the 2026-10-25
regeneration silently reverted the cross-compartment pin of commit 622b635)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OVERRIDES = ROOT / "source" / "agribalyse-4.0-curated-overrides.json"
CO2_STOCK = "Carbon dioxide, to soil or biomass stock"
CO2_STOCK_UUID = "375bc95e-6596-4aa1-9716-80ff51b9da77"

_SPEC = importlib.util.spec_from_file_location(
    "review_40_residuals", ROOT / "scripts" / "review_40_residuals.py"
)
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MOD
_SPEC.loader.exec_module(_MOD)


def _pin_assertions(entry: dict) -> None:
    assert not entry.get("is_unmatchable", False)
    assert entry["tier"] == "CURATED_TARGETED"
    assert entry["target_db"] == "ecoinvent-3.11-biosphere"
    assert entry["target_code"] == CO2_STOCK_UUID
    assert entry["target_name"] == CO2_STOCK
    assert entry["source_context"] == ["air", "non-urban air or from high stacks"]
    assert entry["source_unit"] == entry["target_unit"] == "kilogram"
    assert entry["unit_conversion"] == 1.0


class TestCommittedOverrides:
    def test_co2_to_soil_or_biomass_stock_is_a_targeted_cross_compartment_pin(self):
        payload = json.loads(OVERRIDES.read_text(encoding="utf-8"))
        entries = [e for e in payload["entries"] if e.get("source_name") == CO2_STOCK]
        assert len(entries) == 1
        _pin_assertions(entries[0])


class TestBuildEntries:
    def test_regeneration_emits_the_pin_and_replaces_only_review_entries(self):
        existing = [
            {"source_name": "Kept", "notes": "chemical name synonym"},
            {"source_name": CO2_STOCK, "is_unmatchable": True, "notes": "AGB 4.0 review: stale"},
            {"source_name": "Old reject", "is_unmatchable": True, "notes": "AGB 4.0 review: x"},
        ]
        out = _MOD.build_entries(existing)
        names = [e["source_name"] for e in out]
        assert "Kept" in names
        assert "Old reject" not in names
        pins = [e for e in out if e["source_name"] == CO2_STOCK]
        assert len(pins) == 1
        _pin_assertions(pins[0])
        assert pins[0]["notes"].startswith(_MOD.NOTE_PREFIX)
        assert names == sorted(names, key=str.lower)

    def test_rejects_do_not_contain_a_pinned_flow(self):
        rejected = {name for name, _, _ in _MOD.REJECTS}
        assert CO2_STOCK not in rejected
        assert {name for name, _, _, _ in _MOD.PINS} & rejected == set()
