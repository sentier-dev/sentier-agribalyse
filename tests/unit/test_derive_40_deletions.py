"""Unit tests for the deletion-derivation selection rule.

The 4.0 WO-EI export embeds two kinds of ``Cut-off, S/U`` ecoinvent
references: empty shells (plug-in points for the licensed background)
and non-empty ``Adapted from Ecoinvent`` processes that EVEA modified
deliberately (FR tap water market, waste-treatment chains). Only the
former belong on the deletions list — deleting the latter throws away
real foreground modelling and leaves consumer edges dangling whenever
no 3.11 namesake exists.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "derive_40_deletions",
    Path(__file__).resolve().parents[2] / "scripts" / "derive_40_deletions.py",
)
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules["derive_40_deletions"] = _MOD
_SPEC.loader.exec_module(_MOD)

select_deletions = _MOD.select_deletions


def _process(code, name, products, extra_exchanges=()):
    exchanges = [{"type": "production", "name": p} for p in products]
    exchanges.extend(extra_exchanges)
    return {"type": "process", "code": code, "name": name, "exchanges": exchanges}


STUB = "Tap water {CH}| market for tap water | Cut-off, U - Adapted from Ecoinvent U"
ADAPTED = "Tap water {FR}| market for tap water | Cut-off, U - Adapted from Ecoinvent U"


class TestSelectDeletions:
    def test_empty_shell_is_deleted_with_its_product(self):
        data = [_process("c1", STUB, [STUB])]
        processes, products, stats = select_deletions(data)
        assert [e["source"]["identifier"] for e in processes] == ["c1"]
        assert [e["source"]["name"] for e in products] == [STUB]
        assert stats["empty_shells"] == 1

    def test_content_bearing_adapted_process_is_kept(self):
        data = [
            _process(
                "c2",
                ADAPTED,
                [ADAPTED],
                extra_exchanges=[{"type": "technosphere", "name": "infrastructure"}],
            )
        ]
        processes, products, stats = select_deletions(data)
        assert processes == []
        assert products == []
        assert stats["content_kept"] == 1

    def test_bio_only_aggregate_is_kept(self):
        data = [
            _process(
                "c3",
                STUB,
                [STUB],
                extra_exchanges=[{"type": "biosphere", "name": "Radon-222"}],
            )
        ]
        processes, products, _stats = select_deletions(data)
        assert processes == []
        assert products == []

    def test_product_shared_with_kept_producer_survives(self):
        """A product name produced by BOTH an empty shell and a kept
        content-bearing process must not land on the product deletions —
        otherwise the kept producer becomes an orphan."""
        data = [
            _process("c4", STUB, [STUB]),
            _process(
                "c5",
                STUB + " twin",
                [STUB],
                extra_exchanges=[{"type": "technosphere", "name": "input"}],
            ),
        ]
        processes, products, _stats = select_deletions(data)
        assert [e["source"]["identifier"] for e in processes] == ["c4"]
        assert products == []

    def test_generator_waste_rows_do_not_keep_the_product_alive(self):
        """SimaPro's waste-to-treatment convention parses the GENERATOR's
        waste-service references as ``production`` rows with
        ``functional=False``. Those are consumptions, not co-products: a
        food process 'producing' ``Biowaste {GLO}| treatment …`` must not
        block the deletion of that stub product — otherwise the orphaned
        product survives with an auto-generated unitary production edge
        (an empty zero-burden phantom) and the entire consumer-stage
        waste-treatment burden silently evaluates to zero (the vs-EVEA
        -5-7% systematic under-estimate; artichoke cc_bio -96%)."""
        waste_stub = (
            "Biowaste {GLO}| treatment of biowaste, municipal incineration "
            "| Cut-off, U - Adapted from Ecoinvent U"
        )
        generator = {
            "type": "process",
            "code": "gen1",
            "name": "Artichoke, processed in FR | at consumer",
            "exchanges": [
                {"type": "production", "name": "Artichoke | at consumer", "functional": True},
                {"type": "production", "name": waste_stub, "functional": False, "amount": 2.6},
                {"type": "technosphere", "name": "Artichoke | at supermarket", "amount": 2.5},
            ],
        }
        # The stub in its real parsed shape (TraiEVEA…639): the functional
        # unit sits BACKWARDS on the technosphere side, plus a zero-amount
        # production stub. Its only "content" is its own reference flow.
        backwards_stub = {
            "type": "process",
            "code": "stub1",
            "name": waste_stub,
            "exchanges": [
                {"type": "technosphere", "name": waste_stub, "functional": True, "amount": 1.0},
                {"type": "production", "name": waste_stub, "functional": False, "amount": 0},
            ],
        }
        data = [backwards_stub, generator]
        processes, products, stats = select_deletions(data)
        assert [e["source"]["identifier"] for e in processes] == ["stub1"]
        assert [e["source"]["name"] for e in products] == [waste_stub]
        assert stats["empty_shells"] == 1

    def test_functional_producer_still_keeps_the_product(self):
        """A KEPT process that functionally produces a marker-named product
        (EVEA adaptation with real content) must still protect the name."""
        data = [
            _process("c4b", STUB, [STUB]),
            {
                "type": "process",
                "code": "c5b",
                "name": STUB + " twin",
                "exchanges": [
                    {"type": "production", "name": STUB, "functional": True, "amount": 1.0},
                    {"type": "technosphere", "name": "input", "amount": 1.0},
                ],
            },
        ]
        processes, products, _stats = select_deletions(data)
        assert [e["source"]["identifier"] for e in processes] == ["c4b"]
        assert products == []

    def test_backwards_treatment_with_real_content_is_kept(self):
        """A backwards waste-treatment process (functional unit on the
        technosphere side) that carries REAL content beyond its reference
        flow is an EVEA adaptation — kept, and its product protected."""
        kept = {
            "type": "process",
            "code": "c7",
            "name": STUB,
            "exchanges": [
                {"type": "technosphere", "name": STUB, "functional": True, "amount": 1.0},
                {"type": "production", "name": STUB, "functional": False, "amount": 0},
                {"type": "technosphere", "name": "electricity", "amount": 0.2},
                {"type": "biosphere", "name": "Methane, biogenic", "amount": 0.01},
            ],
        }
        processes, products, stats = select_deletions([kept])
        assert processes == []
        assert products == []
        assert stats["content_kept"] == 1

    def test_non_marker_processes_ignored(self):
        data = [
            _process(
                "c6",
                "Wheat grain, at farm {FR} U",
                ["Wheat grain, at farm {FR} U"],
            )
        ]
        processes, products, _stats = select_deletions(data)
        assert processes == []
        assert products == []

    def test_product_datasets_skipped(self):
        data = [{"type": "product", "code": "p1", "name": STUB, "exchanges": []}]
        processes, products, _stats = select_deletions(data)
        assert processes == []
        assert products == []


class TestWasteToTreatmentContent:
    def test_backwards_stub_with_real_waste_to_treatment_mix_is_kept(self):
        """ADEME's legacy ``Disposal, X {FR}`` datasets are waste-treatment
        processes whose CONTENT is a mix of ecoinvent treatments listed as
        SimaPro 'Waste to treatment' rows (parsed as ``production,
        functional=False`` with non-zero amounts and names different from
        the process's own reference flow). They are not empty shells:
        deleting them drops the packaging-film / cardboard end-of-life of
        their consumers (2026-09-09 validation pass, 15 such datasets)."""
        own = "Disposal, plastic film, to municipal waste treatment {FR} U"
        ds = {
            "type": "process",
            "code": "d1",
            "name": "Disposal, plastic film, to municipal waste treatment {FR}",
            "exchanges": [
                {"type": "technosphere", "name": own, "functional": True, "amount": 1.0},
                {
                    "type": "production",
                    "functional": False,
                    "amount": 0.51,
                    "name": "Waste polyethylene {CH}| treatment of waste polyethylene, municipal incineration | Cut-off, S",
                },
                {
                    "type": "production",
                    "functional": False,
                    "amount": 0.49,
                    "name": "Waste polyethylene {CH}| treatment of waste polyethylene, sanitary landfill | Cut-off, S",
                },
            ],
        }
        processes, products, stats = select_deletions([ds])
        assert processes == []
        assert products == []
        assert stats["content_kept"] == 1

    def test_self_referencing_zero_waste_row_is_still_an_empty_shell(self):
        stub = "Biowaste {CH}| market for biowaste | Cut-off, U"
        ds = {
            "type": "process",
            "code": "s1",
            "name": "market for biowaste CH",
            "exchanges": [
                {"type": "technosphere", "name": stub, "functional": True, "amount": 1.0},
                {"type": "production", "name": stub, "functional": False, "amount": 0},
            ],
        }
        processes, _products, stats = select_deletions([ds])
        assert [e["source"]["identifier"] for e in processes] == ["s1"]
        assert stats["empty_shells"] == 1

    def test_self_referencing_s_copy_row_is_still_an_empty_shell(self):
        """An adapted market whose only content row is the S-version of
        itself (``…| Cut-off, S``) is a pass-through: deleting it and
        relinking by name reaches the same 3.11 dataset."""
        adapted = "Wastewater, average {RoW}| market for wastewater, average | Cut-off, U - Adapted from Ecoinvent U"
        s_copy = "Wastewater, average {RoW}| market for wastewater, average | Cut-off, S"
        ds = {
            "type": "process",
            "code": "s2",
            "name": adapted,
            "exchanges": [
                {"type": "technosphere", "name": adapted, "functional": True, "amount": 1.0},
                {"type": "production", "name": s_copy, "functional": False, "amount": 1.0},
            ],
        }
        processes, _products, stats = select_deletions([ds])
        assert [e["source"]["identifier"] for e in processes] == ["s2"]
        assert stats["empty_shells"] == 1
