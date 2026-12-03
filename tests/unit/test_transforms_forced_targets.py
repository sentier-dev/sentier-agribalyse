"""``ForcedTargetsTransform``: EVEA's wrong-geography copies are rewritten to
the dataset they hold while their names are still in SimaPro form."""

from __future__ import annotations

import sys

import pandas as pd

from tests.fixtures.builders import FakeSimaProImporter, make_dataset, make_registry
from transforms import ForcedTargetsTransform

WO = "Biowaste {RoW}| market for biowaste | Cut-off, U"


def _targets(forced: bool) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "source_name": WO,
                "target_name": "market for biowaste",
                "target_reference_product": "biowaste",
                "target_location": "IN",
                "comment": "EVEA wrong-geography list",
                "forced": forced,
            }
        ]
    )


def _importer() -> FakeSimaProImporter:
    return FakeSimaProImporter(
        data=[
            make_dataset(
                "Hazelnut, at plant {FR} U",
                exchanges=[
                    {"name": WO, "type": "production", "functional": False, "amount": 0.5},
                    {"name": WO, "type": "technosphere", "amount": 1.0, "input": ("db", "x")},
                    {"name": "Tap water {FR} U", "type": "technosphere", "amount": 2.0},
                ],
            )
        ]
    )


def test_listed_name_is_handed_to_randonneur_for_unlinked_edges(settings, monkeypatch) -> None:
    """randonneur is stubbed in unit tests: check what it is asked to do (the
    real rewrite is exercised by the real-data run)."""
    seen: dict = {}

    def migrate(graph, migrations, config):
        seen.update(migrations=migrations, config=config)
        return graph

    monkeypatch.setattr(sys.modules["randonneur"], "migrate_edges", migrate)
    sp = _importer()
    registry = make_registry(settings, ademe_technosphere_targets=_targets(forced=True))
    stats = ForcedTargetsTransform(registry=registry).apply(sp)
    (entry,) = seen["migrations"]["replace"]
    assert entry["source"] == {"name": WO}
    assert entry["target"] == {
        "name": "market for biowaste",
        "reference product": "biowaste",
        "location": "IN",
    }
    # one unlinked edge carries the name; the already linked one is not counted
    assert stats == {"forced_targets": 1, "edges_rewritten": 1}


def test_gap_targets_are_not_applied_here(settings) -> None:
    sp = _importer()
    registry = make_registry(settings, ademe_technosphere_targets=_targets(forced=False))
    stats = ForcedTargetsTransform(registry=registry).apply(sp)
    assert sp.data[0]["exchanges"][0]["name"] == WO
    assert stats == {"forced_targets": 0, "edges_rewritten": 0}


def test_no_registry_targets_is_a_no_op(settings) -> None:
    sp = _importer()
    stats = ForcedTargetsTransform(registry=make_registry(settings)).apply(sp)
    assert sp.data[0]["exchanges"][0]["name"] == WO
    assert stats == {"forced_targets": 0, "edges_rewritten": 0}
