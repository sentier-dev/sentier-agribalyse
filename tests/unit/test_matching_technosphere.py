"""Unit tests for ``TechnosphereMatcher`` — parquet-backed, no SQLite.

After Phase F3 the matcher uses ``EcoinventCatalog`` directly, so the
tests build a tiny in-memory catalog rather than mocking
``sp.match_database`` calls.
"""

from __future__ import annotations

import json
import sys

import pandas as pd
import pytest

from matching.audit import DropTallyTracker
from matching.ecoinvent_catalog import EcoinventActivityRef, EcoinventCatalog
from matching.technosphere import TechnosphereMatcher
from tests.fixtures.builders import (
    FakeSimaProImporter,
    make_dataset,
    make_exchange,
    make_registry,
    make_unit_conversions_df,
)


def _catalog(refs: list[EcoinventActivityRef]) -> EcoinventCatalog:
    db_names = tuple(sorted({r.db for r in refs})) if refs else ()
    return EcoinventCatalog(db_names=db_names, activities=tuple(refs))


def _ref(**kw) -> EcoinventActivityRef:
    base = dict(
        db="ecoinvent-3.9.1-cutoff",
        code="ei-1",
        name="market for tap water",
        unit="kilogram",
        location="RoW",
        reference_product="tap water",
    )
    base.update(kw)
    return EcoinventActivityRef(**base)


class TestTechnosphereMatcherStrict:
    def test_links_exchange_via_full_4_field_match(self, settings):
        sp = FakeSimaProImporter(
            data=[
                make_dataset(
                    "P",
                    exchanges=[
                        make_exchange(
                            type="technosphere",
                            name="market for tap water",
                            unit="kilogram",
                            amount=1.0,
                            location="RoW",
                            **{"reference product": "tap water"},
                        )
                    ],
                )
            ]
        )
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings),
            catalog=_catalog([_ref(code="ei-tap-water")]),
            drops=DropTallyTracker(),
        )
        stats = matcher.match(sp)
        assert stats.n_total == 1
        assert stats.n_linked == 1
        assert sp.data[0]["exchanges"][0]["input"] == (
            "ecoinvent-3.9.1-cutoff",
            "ei-tap-water",
        )

    def test_leaves_unlinked_when_no_match_exists(self, settings):
        sp = FakeSimaProImporter(
            data=[
                make_dataset(
                    "P",
                    exchanges=[
                        make_exchange(
                            type="technosphere",
                            name="ghost",
                            unit="kilogram",
                            amount=1.0,
                        )
                    ],
                )
            ]
        )
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings),
            catalog=_catalog([]),
            drops=DropTallyTracker(),
        )
        stats = matcher.match(sp)
        assert stats.n_linked == 0
        assert "input" not in sp.data[0]["exchanges"][0]


class TestTechnosphereMatcherUnitConversion:
    def test_unit_conversion_rescales_unlinked_technosphere_exchanges(self, settings):
        conv = make_unit_conversions_df(
            [{"source_unit": "m", "target_unit": "km", "multiplier": 0.001}]
        )
        registry = make_registry(settings, unit_conversions=conv)
        sp = FakeSimaProImporter(
            data=[
                make_dataset(
                    "P",
                    exchanges=[
                        make_exchange(type="technosphere", name="Pipe", unit="m", amount=2000.0)
                    ],
                )
            ]
        )
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=registry,
            catalog=_catalog([]),
            drops=DropTallyTracker(),
        )
        stats = matcher.match(sp)
        exc = sp.data[0]["exchanges"][0]
        assert exc["unit"] == "km"
        assert exc["amount"] == pytest.approx(2.0)
        assert stats.n_unit_conversions_applied == 1

    def test_skips_already_linked_exchanges(self, settings):
        conv = make_unit_conversions_df(
            [{"source_unit": "m", "target_unit": "km", "multiplier": 0.001}]
        )
        registry = make_registry(settings, unit_conversions=conv)
        sp = FakeSimaProImporter(
            data=[
                make_dataset(
                    "P",
                    exchanges=[
                        make_exchange(
                            type="technosphere",
                            name="Pipe",
                            unit="m",
                            amount=2000.0,
                            input=("ecoinvent", "preexisting"),
                        )
                    ],
                )
            ]
        )
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=registry,
            catalog=_catalog([]),
            drops=DropTallyTracker(),
        )
        stats = matcher.match(sp)
        exc = sp.data[0]["exchanges"][0]
        assert exc["amount"] == 2000.0  # not rescaled
        assert exc["unit"] == "m"
        assert stats.n_unit_conversions_applied == 0


class TestTechnosphereMatcherCustomFixes:
    def test_custom_fixes_json_loaded_when_present(self, settings, monkeypatch):
        path = settings.paths.custom_technosphere_fixes_json
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"replace": [{"a": 1}, {"a": 2}]}))

        rn = sys.modules["randonneur"]
        called = {"n": 0}
        monkeypatch.setattr(
            rn,
            "migrate_edges",
            lambda graph, migrations, config: called.__setitem__("n", called["n"] + 1) or graph,
        )

        sp = FakeSimaProImporter(data=[make_dataset("P", exchanges=[])])
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings),
            catalog=_catalog([]),
            drops=DropTallyTracker(),
        )
        stats = matcher.match(sp)
        assert called["n"] == 1
        assert stats.custom_fixes_applied == 2


class TestTechnosphereMatcherLegacyWasteSuccessors:
    def test_both_committed_fix_files_are_applied_and_summed(self, settings, monkeypatch):
        """Pass 5 applies the 3.2-era custom fixes AND the 4.0 legacy-waste
        successors (retired ecoinvent-2 waste datasets -> 3.11 successors);
        the stat sums both."""
        p1 = settings.paths.custom_technosphere_fixes_json
        p1.parent.mkdir(parents=True, exist_ok=True)
        p1.write_text(json.dumps({"replace": [{"a": 1}, {"a": 2}]}))
        p2 = settings.paths.legacy_waste_successors_json
        p2.write_text(json.dumps({"replace": [{"b": 1}]}))

        rn = sys.modules["randonneur"]
        called = {"n": 0}
        monkeypatch.setattr(
            rn,
            "migrate_edges",
            lambda graph, migrations, config: called.__setitem__("n", called["n"] + 1) or graph,
        )
        sp = FakeSimaProImporter(data=[make_dataset("P", exchanges=[])])
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings),
            catalog=_catalog([]),
            drops=DropTallyTracker(),
        )
        stats = matcher.match(sp)
        assert called["n"] == 2
        assert stats.custom_fixes_applied == 3


class TestTechnosphereMatcherAdemeTargets:
    """Pass 5b: exact ADEME targets live in the REGISTRY (registry-as-truth) —
    ``registry.ademe_technosphere_targets``, materialised by the registry
    builder from the licensed-local W/EI-derived datapackage."""

    def test_ademe_targets_from_registry_applied_and_counted(self, settings, monkeypatch):
        targets = pd.DataFrame(
            [
                {
                    "source_name": "Acrylic binder {RER}| market for | Cut-off, U",
                    "target_name": "market for acrylic binder, with water, in 54% solution state",
                    "target_reference_product": "acrylic binder, with water, in 54% solution state",
                    "target_location": "RER",
                    "comment": "ADEME W/EI original name",
                },
                {
                    "source_name": "Glucose {GLO}| production | Cut-off, U",
                    "target_name": "glucose production",
                    "target_reference_product": "glucose",
                    "target_location": "GLO",
                    "comment": "ADEME W/EI original name",
                },
            ]
        )
        rn = sys.modules["randonneur"]
        seen = {}
        monkeypatch.setattr(
            rn,
            "migrate_edges",
            lambda graph, migrations, config: seen.update(migrations) or graph,
        )
        sp = FakeSimaProImporter(data=[make_dataset("P", exchanges=[])])
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings, ademe_technosphere_targets=targets),
            catalog=_catalog([]),
            drops=DropTallyTracker(),
        )
        stats = matcher.match(sp)
        assert stats.ademe_targets_applied == 2
        assert seen["replace"][0]["source"] == {
            "name": "Acrylic binder {RER}| market for | Cut-off, U"
        }
        assert seen["replace"][0]["target"] == {
            "name": "market for acrylic binder, with water, in 54% solution state",
            "reference product": "acrylic binder, with water, in 54% solution state",
            "location": "RER",
        }

    def test_empty_registry_targets_skip_the_pass(self, settings, monkeypatch):
        rn = sys.modules["randonneur"]
        called = {"n": 0}
        monkeypatch.setattr(
            rn,
            "migrate_edges",
            lambda graph, migrations, config: called.__setitem__("n", called["n"] + 1) or graph,
        )
        sp = FakeSimaProImporter(data=[make_dataset("P", exchanges=[])])
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings),
            catalog=_catalog([]),
            drops=DropTallyTracker(),
        )
        stats = matcher.match(sp)
        assert stats.ademe_targets_applied == 0
        assert called["n"] == 0  # no custom fixes file, no ademe targets


class TestTechnosphereMatcherRelaxed:
    def test_relaxed_match_recovers_capitalised_reference_product_drift(self, settings):
        """SimaPro encodes the refprod as 'Drying of feed grain' (capital D);
        ecoinvent stores 'drying of feed grain' (lowercase). Strict match misses;
        relaxed (3-field) match recovers it."""
        sp = FakeSimaProImporter(
            data=[
                make_dataset(
                    "P",
                    exchanges=[
                        make_exchange(
                            type="technosphere",
                            name="drying of feed grain",
                            unit="kilogram",
                            amount=1.0,
                            location="CA-QC",
                            **{"reference product": "Drying of feed grain"},
                        )
                    ],
                )
            ]
        )
        # Ecoinvent has the lowercase refprod — strict match would miss
        # because of the capitalised refprod on the exchange. Relaxed match
        # drops refprod and links uniquely.
        catalog = _catalog(
            [
                _ref(
                    code="ei-drying-grain",
                    name="drying of feed grain",
                    unit="kilogram",
                    location="CA-QC",
                    reference_product="drying of feed grain",
                )
            ]
        )
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings),
            catalog=catalog,
            drops=DropTallyTracker(),
        )
        stats = matcher.match(sp)
        assert stats.n_linked == 1
        assert sp.data[0]["exchanges"][0]["input"] == (
            "ecoinvent-3.9.1-cutoff",
            "ei-drying-grain",
        )


class TestTechnosphereMatcherCounts:
    def test_counts_technosphere_total_and_linked(self, settings):
        sp = FakeSimaProImporter(
            data=[
                make_dataset(
                    "P",
                    exchanges=[
                        make_exchange(type="technosphere", name="A", unit="kg", input=("db", "a")),
                        make_exchange(type="technosphere", name="B", unit="kg"),
                        make_exchange(type="biosphere", name="bio", unit="kg"),
                    ],
                )
            ]
        )
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings),
            catalog=_catalog([]),
            drops=DropTallyTracker(),
        )
        stats = matcher.match(sp)
        # Only technosphere exchanges counted; biosphere ignored.
        assert stats.n_total == 2
        assert stats.n_linked == 1


class TestTechnosphereMatcherSimaProForm:
    """Agribalyse 4.0 (``simapro_form_matching = decomposition``)."""

    @pytest.fixture
    def settings(self, settings):
        return settings.with_agribalyse("4.0")

    """Composite SimaPro-form names (``RefProd {LOC}| activity | Cut-off, U``)
    decompose into catalog fields when every other pass leaves them unlinked.

    These edges appear when the AGB 4.0 embedded ecoinvent stubs are
    deleted: the consumer edge keeps the stub's SimaPro display name, which
    the version-pinned ``simapro-ecoinvent-3.9.1-cutoff`` datapackage does
    not know (new/renamed 3.10+/3.11 activities, and every name carrying
    the 4.0-only ``- Adapted from Ecoinvent`` provenance suffix)."""

    def _matcher(self, settings, refs):
        return TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings),
            catalog=_catalog(refs),
            drops=DropTallyTracker(),
        )

    def _sp(self, name, unit="kilogram"):
        return FakeSimaProImporter(
            data=[
                make_dataset(
                    "P",
                    exchanges=[
                        make_exchange(type="technosphere", name=name, unit=unit, amount=1.0)
                    ],
                )
            ]
        )

    def test_links_plain_cutoff_u_form(self, settings):
        sp = self._sp(
            "Transport, freight, lorry {GLO}| transport, freight, lorry, unspecified | Cut-off, U"
        )
        matcher = self._matcher(
            settings,
            [
                _ref(
                    code="ei-lorry",
                    name="transport, freight, lorry, unspecified",
                    unit="kilogram",
                    location="GLO",
                    reference_product="transport, freight, lorry",
                )
            ],
        )
        stats = matcher.match(sp)
        assert stats.n_linked == 1
        assert sp.data[0]["exchanges"][0]["input"] == ("ecoinvent-3.9.1-cutoff", "ei-lorry")

    def test_links_adapted_from_ecoinvent_suffix(self, settings):
        sp = self._sp(
            "Tap water {RoW}| market for tap water | Cut-off, U - Adapted from Ecoinvent U"
        )
        matcher = self._matcher(settings, [_ref(code="ei-tap")])
        stats = matcher.match(sp)
        assert stats.n_linked == 1
        assert sp.data[0]["exchanges"][0]["input"] == ("ecoinvent-3.9.1-cutoff", "ei-tap")

    def test_links_system_process_cutoff_s_form(self, settings):
        sp = self._sp(
            "Municipal solid waste {CH}| treatment of municipal solid waste, sanitary landfill | Cut-off, S"
        )
        matcher = self._matcher(
            settings,
            [
                _ref(
                    code="ei-msw",
                    name="treatment of municipal solid waste, sanitary landfill",
                    unit="kilogram",
                    location="CH",
                    reference_product="municipal solid waste",
                )
            ],
        )
        stats = matcher.match(sp)
        assert stats.n_linked == 1
        assert sp.data[0]["exchanges"][0]["input"] == ("ecoinvent-3.9.1-cutoff", "ei-msw")

    def test_reconstructs_abbreviated_activity_from_refprod_prefix(self, settings):
        """``Avocado {GLO}| production`` — SimaPro elides the product from the
        activity name; ecoinvent's activity is ``avocado production``."""
        sp = self._sp("Avocado {GLO}| production | Cut-off, U - Adapted from Ecoinvent U")
        matcher = self._matcher(
            settings,
            [
                _ref(
                    code="ei-avocado",
                    name="avocado production",
                    unit="kilogram",
                    location="GLO",
                    reference_product="avocado",
                )
            ],
        )
        stats = matcher.match(sp)
        assert stats.n_linked == 1
        assert sp.data[0]["exchanges"][0]["input"] == ("ecoinvent-3.9.1-cutoff", "ei-avocado")

    def test_reconstructs_abbreviated_market_from_refprod_suffix(self, settings):
        """``Electricity, low voltage {FR}| market for`` → ``market for
        electricity, low voltage``."""
        sp = self._sp(
            "Electricity, low voltage {FR}| market for | Cut-off, U", unit="kilowatt hour"
        )
        matcher = self._matcher(
            settings,
            [
                _ref(
                    code="ei-elec",
                    name="market for electricity, low voltage",
                    unit="kilowatt hour",
                    location="FR",
                    reference_product="electricity, low voltage",
                )
            ],
        )
        stats = matcher.match(sp)
        assert stats.n_linked == 1
        assert sp.data[0]["exchanges"][0]["input"] == ("ecoinvent-3.9.1-cutoff", "ei-elec")

    def test_relaxed_fallback_when_refprod_differs(self, settings):
        """Unique (name, unit, location) hit links even when the catalog's
        reference product deviates from the SimaPro product segment."""
        sp = self._sp(
            "Waste bitumen {CH}| treatment of waste bitumen, sanitary landfill | Cut-off, U"
        )
        matcher = self._matcher(
            settings,
            [
                _ref(
                    code="ei-bitumen",
                    name="treatment of waste bitumen, sanitary landfill",
                    unit="kilogram",
                    location="CH",
                    reference_product="electricity, medium voltage",
                )
            ],
        )
        stats = matcher.match(sp)
        assert stats.n_linked == 1
        assert sp.data[0]["exchanges"][0]["input"] == ("ecoinvent-3.9.1-cutoff", "ei-bitumen")

    def test_non_simapro_form_names_stay_unlinked(self, settings):
        sp = self._sp(
            "Treatment of biowaste, anaerobic digestion, allocation cut-off on process {RER} U"
        )
        matcher = self._matcher(settings, [_ref(code="ei-any")])
        stats = matcher.match(sp)
        assert stats.n_linked == 0
        assert "input" not in sp.data[0]["exchanges"][0]

    def test_ambiguous_decomposition_stays_unlinked(self, settings):
        sp = self._sp("Tap water {RoW}| market for tap water | Cut-off, U")
        twin_a = _ref(code="ei-a", reference_product="something else")
        twin_b = _ref(code="ei-b", reference_product="something other")
        matcher = self._matcher(settings, [twin_a, twin_b])
        stats = matcher.match(sp)
        assert stats.n_linked == 0
        assert "input" not in sp.data[0]["exchanges"][0]

    def test_already_linked_exchanges_untouched(self, settings):
        sp = FakeSimaProImporter(
            data=[
                make_dataset(
                    "P",
                    exchanges=[
                        make_exchange(
                            type="technosphere",
                            name="Tap water {RoW}| market for tap water | Cut-off, U",
                            unit="kilogram",
                            amount=1.0,
                            input=("agb", "internal"),
                        )
                    ],
                )
            ]
        )
        matcher = self._matcher(settings, [_ref(code="ei-tap")])
        matcher.match(sp)
        assert sp.data[0]["exchanges"][0]["input"] == ("agb", "internal")


class TestTechnosphereMatcherElectricity:
    def test_converts_megajoule_electricity_before_strict_match(self, settings):
        sp = FakeSimaProImporter(
            data=[
                make_dataset(
                    "P",
                    exchanges=[
                        make_exchange(
                            type="technosphere",
                            name="Electricity, low voltage",
                            unit="megajoule",
                            amount=3.6,
                            location="FR",
                            **{"reference product": "electricity, low voltage"},
                        )
                    ],
                )
            ]
        )
        catalog = _catalog(
            [
                _ref(
                    code="ei-elec-fr",
                    name="electricity, low voltage",
                    unit="kilowatt hour",
                    location="FR",
                    reference_product="electricity, low voltage",
                )
            ]
        )
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings),
            catalog=catalog,
            drops=DropTallyTracker(),
        )
        # The strict match in the strict pass uses the lowercased name from
        # the source. We crafted the source name to match the catalog exactly
        # after the unit shift.
        stats = matcher.match(sp)
        exc = sp.data[0]["exchanges"][0]
        # Unit converted MJ → kWh.
        assert exc["unit"] == "kilowatt hour"
        assert exc["amount"] == pytest.approx(1.0)
        # Linked to the kWh-shaped ecoinvent activity.
        assert stats.n_linked == 1


class TestTechnosphereMatcherNamedRedirects:
    """A dataset rebuilt under its SimaPro name is linked before any other
    pass can rewrite the name (it quotes an ecoinvent dataset)."""

    def test_a_rebuilt_dataset_is_linked_by_its_name_first(self, settings, monkeypatch):
        name = "Combustion diesel (from data :Transport, barge {RER}| processing | Cut-off, U) U"
        rn = sys.modules["randonneur"]
        monkeypatch.setattr(rn, "migrate_edges", lambda graph, migrations, config: graph)
        exchange = {"name": name, "unit": "kg", "amount": 0.85, "type": "technosphere"}
        sp = FakeSimaProImporter(data=[make_dataset("P", exchanges=[exchange])])
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings),
            catalog=_catalog([]),
            drops=DropTallyTracker(),
            name_redirects={name: ("agribalyse-4.0", "ecoinvent-combustion-extract-product-x")},
        )

        matcher.match(sp)

        assert sp.data[0]["exchanges"][0]["input"] == (
            "agribalyse-4.0",
            "ecoinvent-combustion-extract-product-x",
        )


class TestTechnosphereMatcherSimaproFormResolver:
    """Agribalyse 3.2 (``simapro_form_matching = resolver``); the default fixture is 3.2."""

    def _matcher(self, settings, refs):
        return TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings),
            catalog=_catalog(refs),
            drops=DropTallyTracker(),
        )

    def _sp(self, unit="kilogram"):
        return FakeSimaProImporter(
            data=[
                make_dataset(
                    "P",
                    exchanges=[
                        make_exchange(
                            type="technosphere",
                            name=(
                                "Soybean seed, for sowing {GLO}| market for | Cut-off, U - "
                                "Copied from Ecoinvent U"
                            ),
                            unit=unit,
                            amount=2.0,
                        )
                    ],
                )
            ]
        )

    def test_links_a_copied_reference_with_a_truncated_name(self, settings):
        sp = self._sp()
        ref = _ref(
            code="ei-seed",
            name="market for soybean seed, for sowing",
            location="GLO",
            reference_product="soybean seed, for sowing",
        )

        stats = self._matcher(settings, [ref]).match(sp)

        exc = sp.data[0]["exchanges"][0]
        assert exc["input"] == ("ecoinvent-3.9.1-cutoff", "ei-seed")
        assert exc["name"] == "market for soybean seed, for sowing"
        assert exc["location"] == "GLO"
        assert exc["reference product"] == "soybean seed, for sowing"
        assert exc["amount"] == 2.0
        assert stats.n_simapro_form_linked == 1
        assert stats.n_linked == 1

    def test_unit_mismatch_stays_unlinked_and_is_counted(self, settings):
        sp = self._sp(unit="cubic meter")
        ref = _ref(code="ei-seed", name="market for soybean seed, for sowing", location="GLO")

        stats = self._matcher(settings, [ref]).match(sp)

        assert "input" not in sp.data[0]["exchanges"][0]
        assert stats.n_simapro_form_linked == 0
        assert stats.n_simapro_form_unit_mismatch == 1


class TestTechnosphereMatcherRedirectsResolver:
    def _sp(self, name):
        return FakeSimaProImporter(
            data=[
                make_dataset(
                    "P",
                    exchanges=[
                        make_exchange(type="technosphere", name=name, unit="kilogram", amount=2.0)
                    ],
                )
            ]
        )

    def test_reference_to_a_rebuilt_unit_copy_points_to_the_rebuilt_product(self, settings):
        sp = self._sp("Soybean {GLO}| market for soybean | Cut-off, U - Copied from Ecoinvent U")
        ref = _ref(
            code="mkt", name="market for soybean", location="GLO", reference_product="soybean"
        )
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings),
            catalog=_catalog([ref]),
            drops=DropTallyTracker(),
            redirects={("ecoinvent-3.9.1-cutoff", "mkt"): ("agribalyse-3.2", "rebuilt-mkt")},
        )

        stats = matcher.match(sp)

        assert sp.data[0]["exchanges"][0]["input"] == ("agribalyse-3.2", "rebuilt-mkt")
        assert stats.n_simapro_form_linked == 1

    def test_named_redirect_links_a_block_that_is_not_an_ecoinvent_activity(self, settings):
        name = "Combustion diesel (from data :Transport, barge {RER}| processing | Cut-off, U) U"
        sp = self._sp(name)
        matcher = TechnosphereMatcher(
            settings=settings,
            registry=make_registry(settings),
            catalog=_catalog([]),
            drops=DropTallyTracker(),
            name_redirects={name: ("agribalyse-3.2", "extract")},
        )

        stats = matcher.match(sp)

        assert sp.data[0]["exchanges"][0]["input"] == ("agribalyse-3.2", "extract")
        assert stats.n_linked == 1
