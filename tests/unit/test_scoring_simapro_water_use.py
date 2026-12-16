"""Tests for ``scoring.simapro_water_use``: water use scored per exchange,
with the factors and rules of SimaPro's adapted EF 3.1 method."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from scipy import sparse as sp

from scoring.exchange_frame_builder import ExchangeFrameBuilder
from scoring.matrix_builder import BuiltMatrix, CharacterizationBuilder
from scoring.simapro_water_use import (
    SimaProWaterUse,
    SimaProWaterUseFactors,
    WaterFlow,
)

FID = ExchangeFrameBuilder.flow_id_for
BIO = "ecoinvent-3.9.1-biosphere"
EI = "ecoinvent-3.9.1-cutoff"
AGB = "agribalyse-3.2"

# (method, compartment, sub_compartment, name, cf, flow_unit)
_ROWS = [
    ("Water use", "Raw", "(unspecified)", "Water, river, FR", 6.98, "m3"),
    ("Water use", "Raw", "(unspecified)", "Water, river, GLO", 42.95, "m3"),
    ("Water use", "Raw", "(unspecified)", "Water, river", 42.95, "m3"),
    ("Water use", "Raw", "(unspecified)", "Water, well, FR", 6.98, "m3"),
    ("Water use", "Raw", "(unspecified)", "Water, well", 42.95, "m3"),
    (
        "Water use",
        "Raw",
        "(unspecified)",
        "Water, cooling, unspecified natural origin/kg",
        0.04295,
        "kg",
    ),
    ("Water use", "Water", "(unspecified)", "Water, FR", -6.98, "m3"),
    ("Water use", "Water", "river", "Water, FR", -6.97, "m3"),
    ("Water use", "Water", "(unspecified)", "Water", -42.955, "m3"),
    ("Water use", "Water", "ocean", "Water", 0.0, "m3"),
    # As in SimaPro's table: long-term groundwater lists the regional and GLO
    # names, not the plain ``Water``.
    ("Water use", "Water", "groundwater, long-term", "Water, GLO", 0.0, "m3"),
    ("Water use", "Water", "(unspecified)", "Turbined water", -42.95, "m3"),
    # SimaPro's own spelling: ``Waste water`` per kg, ``Waste water/m3`` per m3.
    ("Water use", "Water", "(unspecified)", "Waste water", -0.042955, "kg"),
    ("Water use", "Water", "ocean", "Turbined water", 0.0, "m3"),
    ("Climate change", "Air", "(unspecified)", "Water", 99.0, "m3"),
]


def _table(rows=_ROWS) -> pd.DataFrame:
    return pd.DataFrame(
        rows,
        columns=["simapro_method", "compartment", "sub_compartment", "name", "cf", "flow_unit"],
    )


@pytest.fixture
def factors() -> SimaProWaterUseFactors:
    return SimaProWaterUseFactors.from_table(_table())


class TestSimaProWaterUseFactors:
    def test_keeps_only_water_use_and_scores_per_m3(self, factors):
        assert ("Air", "(unspecified)", "Water") not in factors.per_m3
        kg = factors.per_m3[
            ("Raw", "(unspecified)", "Water, cooling, unspecified natural origin/kg")
        ]
        assert kg == pytest.approx(42.95)

    def test_refuses_a_unit_it_cannot_score_in_m3(self):
        with pytest.raises(ValueError, match="per 'l'"):
            SimaProWaterUseFactors.from_table(
                _table([("Water use", "Raw", "(unspecified)", "Water, lake", 1.0, "l")])
            )

    def test_own_sub_compartment_then_unspecified(self, factors):
        assert factors.for_name("Water", "river", "Water, FR") == -6.97
        assert factors.for_name("Water", "groundwater", "Water, FR") == -6.98
        assert factors.for_name("Water", "ocean", "Water") == 0.0
        # Not listed for long-term groundwater: an (unspecified) release.
        assert factors.for_name("Water", "groundwater, long-term", "Water") == -42.955
        assert factors.for_name("Water", "groundwater, long-term", "Water, GLO") == 0.0
        assert factors.for_name("Water", "(unspecified)", "Water, mystery") is None

    def test_location_then_glo_then_plain_name(self, factors):
        assert factors.for_location("Raw", "in water", "Water, river", "FR") == (6.98, "regional")
        assert factors.for_location("Raw", "in water", "Water, river", "BR") == (42.95, "glo")
        assert factors.for_location("Raw", "in water", "Water, well", "BR") == (42.95, "plain")
        assert factors.for_location("Water", "(unspecified)", "Water", "") == (-42.955, "plain")
        assert factors.for_location("Water", "(unspecified)", "Brine", "FR") == (None, "not_listed")

    def test_the_plain_name_per_m3_comes_last(self):
        """SimaPro spells some flows only per m3 (``Waste water/m3``); the
        name per kg, when listed, comes first."""
        per_m3 = ("Water use", "Water", "(unspecified)", "Brine/m3", -1.5, "m3")
        both = ("Water use", "Water", "(unspecified)", "Brine", -0.002, "kg")
        only_m3 = SimaProWaterUseFactors.from_table(_table([per_m3]))
        assert only_m3.for_location("Water", "river", "Brine", "FR") == (-1.5, "plain")
        kg_first = SimaProWaterUseFactors.from_table(_table([per_m3, both]))
        assert kg_first.for_location("Water", "river", "Brine", "FR") == (-2.0, "plain")

    @pytest.mark.parametrize(
        ("context", "expected"),
        [
            (("water", "surface water"), ("Water", "river")),
            (("water", "ground-, long-term"), ("Water", "groundwater, long-term")),
            (("water", "ground-"), ("Water", "groundwater")),
            (("water",), ("Water", "(unspecified)")),
            (("water", "unspecified"), ("Water", "(unspecified)")),
            (("natural resource", "in water"), ("Raw", "in water")),
            (("Resources", ""), ("Raw", "(unspecified)")),
            (("air", "unspecified"), None),
            ((), None),
            (None, None),
        ],
    )
    def test_maps_our_contexts_to_simapro_compartments(self, context, expected):
        assert SimaProWaterUseFactors.compartment(context) == expected

    def test_loads_the_parsed_cache_when_the_export_is_absent(self, tmp_path):
        cache = tmp_path / "cfs.parquet"
        _table().to_parquet(cache)
        factors = SimaProWaterUseFactors.load(tmp_path / "absent.XLSX", cache)
        assert factors.for_name("Water", "(unspecified)", "Turbined water") == -42.95

    def test_load_refuses_missing_sources_and_a_table_without_the_method(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="water use is scored with it"):
            SimaProWaterUseFactors.load(tmp_path / "absent.XLSX", tmp_path / "absent.parquet")
        cache = tmp_path / "other.parquet"
        _table([_ROWS[-1]]).to_parquet(cache)
        with pytest.raises(ValueError, match="no 'Water use' rows"):
            SimaProWaterUseFactors.load(tmp_path / "absent.XLSX", cache)


def _bio(code: str) -> tuple[str, str]:
    return (BIO, code)


M3, KG = "cubic meter", "kilogram"


def _biosphere_catalog(extra: tuple = ()) -> pd.DataFrame:
    rows = [
        ("river", "Water, river", ["natural resource", "in water"], "", M3),
        ("well", "Water, well, in ground", ["natural resource", "in ground"], "", M3),
        ("release", "Water", ["water", "surface water"], "", M3),
        ("release_unspec", "Water", ["water"], "", M3),
        ("release_lt", "Water", ["water", "ground-, long-term"], "", M3),
        ("release@FR", "Water", ["water", "surface water"], "FR", M3),
        ("evap", "Water", ["air"], "", M3),
        ("co2", "Carbon dioxide, fossil", ["air"], "", KG),
        ("cu", "Copper, ion", ["water"], "", KG),
        ("waste", "Non-hazardous waste disposed", ["inventory indicator", "waste"], "", KG),
        *extra,
    ]
    return pd.DataFrame(
        [(BIO, code, name, cats, region, unit) for code, name, cats, region, unit in rows],
        columns=["database", "code", "name", "categories", "region", "unit"],
    )


def _ei_catalog() -> pd.DataFrame:
    return pd.DataFrame(
        [(EI, "ei_fr", "FR"), (EI, "ei_row", "RoW")],
        columns=["database", "code", "location"],
    )


def _bio_exchange(
    name: str, context: tuple[str, ...], code: str, amount: float, unit: str = M3
) -> dict:
    return {
        "type": "biosphere",
        "name": name.split(", FR")[0],
        "_regional_source_name": name,
        "context": list(context),
        "input": _bio(code),
        "amount": amount,
        "unit": unit,
    }


def _ecoinvent_exchange(code: str, amount: float) -> dict:
    """As the rebuilders add them: no SimaPro name, no compartment, no unit."""
    return {"type": "biosphere", "input": _bio(code), "amount": amount}


def _sp_data() -> list[dict]:
    return [
        {
            "database": AGB,
            "code": "agb_a",
            "type": "process",
            "location": None,
            "exchanges": [
                _bio_exchange("Water, river, FR", ("natural resource", "in water"), "river", 2.0),
                # SimaPro scores ``Turbined water`` by its name, whatever row it links to.
                _bio_exchange("Turbined water", ("water", "unspecified"), "release_lt", 1.0),
                _bio_exchange("Water, FR", ("water", "surface water"), "release@FR", 0.5),
                _bio_exchange("Water", ("air",), "evap", 3.0),
                _bio_exchange("Water, mystery", ("water", "unspecified"), "release_unspec", 1.0),
                _bio_exchange("Copper, ion", ("water", "unspecified"), "cu", 0.2, KG),
                {"type": "technosphere", "input": (AGB, "p"), "amount": 1.0},
                {"type": "biosphere", "input": None, "amount": 9.0, "context": ["water"]},
            ],
        },
        {
            "database": AGB,
            "code": "agb_w",
            "type": "process",
            "exchanges": [
                _bio_exchange("Water, river, FR", ("natural resource", "in water"), "river", 3.0),
                _bio_exchange("Water, river", ("natural resource", "in water"), "river", 1.0),
            ],
        },
        {
            "database": AGB,
            "code": "agb_m",
            "type": "multifunctional",
            "exchanges": [
                _bio_exchange("Water, river, FR", ("natural resource", "in water"), "river", 4.0),
            ],
        },
        {
            "database": AGB,
            "code": "agb_r",
            "type": "process",
            "location": "FR",
            "tags": {"rebuilt_from": f"{EI}:ei_row"},
            "exchanges": [_ecoinvent_exchange("river", 1.0)],
        },
        # ADEME's adapted copy of the French process: the CSV gives it no
        # geography. One river line is ADEME's own, two lines are ecoinvent's.
        {
            "database": AGB,
            "code": "agb_adapted",
            "type": "process",
            "location": None,
            "tags": {"rebuilt_from": f"{EI}:ei_fr"},
            "exchanges": [
                _bio_exchange("Water, river", ("natural resource", "in water"), "river", 1.0),
                _ecoinvent_exchange("river", 3.0),
                _ecoinvent_exchange("well", 2.0),
            ],
        },
        {
            "database": AGB,
            "code": "p",
            "type": "product",
            "exchanges": [_bio_exchange("Water, river, FR", ("natural resource",), "river", 9.0)],
        },
    ]


CHILD = 9001


@pytest.fixture
def water(factors) -> SimaProWaterUse:
    return SimaProWaterUse.from_sources(
        factors=factors,
        sp_data=_sp_data(),
        biosphere_catalog=_biosphere_catalog(),
        ei_catalog=_ei_catalog(),
        synthetic_provenance={CHILD: (FID((AGB, "agb_m")), 77)},
    )


class TestSimaProWaterUse:
    def test_agribalyse_exchanges_score_by_their_own_simapro_name(self, water):
        a = FID((AGB, "agb_a"))
        assert water.factor(FID(_bio("river")), a) == (6.98, "exchange_name")
        assert water.factor(FID(_bio("release_lt")), a) == (-42.95, "exchange_name")
        assert water.factor(FID(_bio("release@FR")), a) == (-6.97, "exchange_name")

    def test_a_name_the_method_does_not_list_scores_zero_and_is_reported(self, water):
        """On a water row it scores zero, as in SimaPro, not the row's global
        factor; on any other row it is neither kept nor reported."""
        a = FID((AGB, "agb_a"))
        assert water.factor(FID(_bio("release_unspec")), a) == (0.0, "exchange_name")
        assert dict(water.unlisted_names) == {"Water, mystery": 1}
        assert (FID(_bio("cu")), a) not in water.exchange_factors

    def test_a_row_a_listed_exchange_reaches_keeps_its_other_exchanges(self, factors):
        """A water exchange linked to a non-water row shares that row with the
        dataset's other exchanges: the entry is their sum, so all count."""
        mixed = SimaProWaterUse.from_sources(
            factors=factors,
            sp_data=[
                {
                    "database": AGB,
                    "code": "agb_x",
                    "type": "process",
                    "exchanges": [
                        _bio_exchange("Water, FR", ("water", "surface water"), "cu", 1.0, KG),
                        _bio_exchange("Copper, ion", ("water", "unspecified"), "cu", 1.0, KG),
                    ],
                }
            ],
            biosphere_catalog=_biosphere_catalog(),
            ei_catalog=_ei_catalog(),
        )
        f, how = mixed.factor(FID(_bio("cu")), FID((AGB, "agb_x")))
        # per kilogram of the row: 1 kg of water (0.001 m3) of the 2 kg on it
        assert (f, how) == (pytest.approx(-6.97 * 0.001 / 2), "exchange_name")
        assert dict(mixed.unlisted_names) == {"Copper, ion": 1}

    def test_an_exchange_in_kilograms_scores_per_kilogram_of_its_row(self, factors):
        """SimaPro scores 180 kg of ``Waste water`` as 0.18 m3. The matrix keeps
        the 180 in the unit of the row it links to (a mass row here), so the
        factor must be per kilogram, not per m3 (that was 1,000 times too much)."""
        feed = SimaProWaterUse.from_sources(
            factors=factors,
            sp_data=[
                {
                    "database": AGB,
                    "code": "feed",
                    "type": "process",
                    "exchanges": [
                        _bio_exchange("Waste water", ("Emissions to water", ""), "waste", 180.0, KG)
                    ],
                }
            ],
            biosphere_catalog=_biosphere_catalog(),
            ei_catalog=_ei_catalog(),
        )
        f, how = feed.factor(FID(_bio("waste")), FID((AGB, "feed")))
        assert how == "exchange_name"
        assert 180.0 * f == pytest.approx(0.18 * -42.955)

    def test_an_exchange_in_litres_on_a_cubic_metre_row_keeps_the_m3_factor(self, factors):
        litres = SimaProWaterUse.from_sources(
            factors=factors,
            sp_data=[
                {
                    "database": AGB,
                    "code": "l",
                    "type": "process",
                    "exchanges": [
                        _bio_exchange(
                            "Water, river, FR",
                            ("natural resource", "in water"),
                            "river",
                            500.0,
                            "litre",
                        )
                    ],
                }
            ],
            biosphere_catalog=_biosphere_catalog(),
            ei_catalog=_ei_catalog(),
        )
        assert litres.factor(FID(_bio("river")), FID((AGB, "l"))) == (
            pytest.approx(6.98),
            "exchange_name",
        )

    @staticmethod
    def _one_exchange(code: str, unit: str) -> list[dict]:
        return [
            {
                "database": AGB,
                "code": "bq",
                "type": "process",
                "exchanges": [
                    _bio_exchange("Water, FR", ("water", "surface water"), code, 1.0, unit)
                ],
            }
        ]

    def test_refuses_a_scored_exchange_in_a_unit_that_is_no_quantity_of_water(self, factors):
        """Even on a row of the same unit, where nothing needs converting: it
        would otherwise score zero without a word."""
        nuclide = ("nuclide", "Manganese-55", ["water", "ground-"], "", "kilo Becquerel")
        with pytest.raises(ValueError, match="'Water, FR' in 'bq' is in 'kilo Becquerel'"):
            SimaProWaterUse.from_sources(
                factors=factors,
                sp_data=self._one_exchange("nuclide", "kilo Becquerel"),
                biosphere_catalog=_biosphere_catalog((nuclide,)),
                ei_catalog=_ei_catalog(),
            )

    def test_refuses_an_exchange_it_cannot_express_in_its_rows_unit(self, factors):
        nuclide = ("nuclide", "Manganese-55", ["water", "ground-"], "", "kilo Becquerel")
        with pytest.raises(ValueError, match=r"cannot express.*'Water, FR', 'cubic meter'"):
            SimaProWaterUse.from_sources(
                factors=factors,
                sp_data=self._one_exchange("nuclide", M3),
                biosphere_catalog=_biosphere_catalog((nuclide,)),
                ei_catalog=_ei_catalog(),
            )

    def test_a_water_row_in_kilograms_scores_per_kilogram_by_location(self, factors):
        kg_row = ("release_kg", "Water", ["water"], "", KG)
        water = SimaProWaterUse.from_sources(
            factors=factors,
            sp_data=[],
            biosphere_catalog=_biosphere_catalog((kg_row,)),
            ei_catalog=_ei_catalog(),
        )
        f, how = water.factor(FID(_bio("release_kg")), FID((EI, "ei_row")))
        assert (f, how) == (pytest.approx(-42.955 / 1000), "plain")

    def test_refuses_a_water_row_in_a_unit_that_is_no_quantity_of_water(self, factors):
        bq_row = ("release_bq", "Water", ["water"], "", "kilo Becquerel")
        with pytest.raises(ValueError, match=r"'Water'.*'kilo Becquerel'"):
            SimaProWaterUse.from_sources(
                factors=factors,
                sp_data=[],
                biosphere_catalog=_biosphere_catalog((bq_row,)),
                ei_catalog=_ei_catalog(),
            )

    def test_exchanges_on_one_row_give_their_amount_weighted_factor(self, water):
        f, how = water.factor(FID(_bio("river")), FID((AGB, "agb_w")))
        assert how == "exchange_name"
        assert f == pytest.approx((3.0 * 6.98 + 1.0 * 42.95) / 4.0)

    def test_an_allocator_child_scores_by_its_parent(self, water):
        assert water.factor(FID(_bio("river")), CHILD) == (6.98, "exchange_name")

    def test_a_rebuilt_process_scores_by_its_location(self, water):
        assert water.factor(FID(_bio("river")), FID((AGB, "agb_r"))) == (6.98, "regional")

    def test_a_rebuilt_process_without_geography_has_the_one_of_its_source(self, water):
        """The cocoa of 4.0: without it, the releases of the adapted bean scored
        with the global factor and its irrigation with the regional one."""
        adapted = FID((AGB, "agb_adapted"))
        assert water.locations[adapted] == "FR"
        assert water.factor(FID(_bio("well")), adapted) == (6.98, "regional")

    def test_an_adapted_system_process_has_the_place_in_its_own_name(self, factors):
        """ADEME's ``{FR}`` plastics processing starts from a European activity;
        its block in the export holds French water flows."""
        name = "Extrusion {FR}| extrusion | Cut-off, S - Adapted from Ecoinvent U"
        dataset = {
            "database": AGB,
            "code": "agb_s",
            "name": name,
            "type": "process",
            "tags": {"rebuilt_from": f"{EI}:ei_row"},
            "exchanges": [_ecoinvent_exchange("river", 1.0)],
        }
        water = SimaProWaterUse.from_sources(
            factors=factors,
            sp_data=[dataset, {**dataset, "code": "agb_u", "name": name.replace(", S", ", U")}],
            biosphere_catalog=_biosphere_catalog(),
            ei_catalog=_ei_catalog(),
        )
        river = FID(_bio("river"))
        assert water.factor(river, FID((AGB, "agb_s"))) == (6.98, "regional")
        assert water.factor(river, FID((AGB, "agb_u"))) == (42.95, "glo")

    def test_ademes_own_line_in_a_rebuilt_process_scores_by_its_name(self, water):
        factor, how = water.factor(FID(_bio("river")), FID((AGB, "agb_adapted")))
        # 1 m3 by ADEME's plain name, 3 m3 of ecoinvent's French river water.
        assert factor == pytest.approx((1.0 * 42.95 + 3.0 * 6.98) / 4.0)
        assert how == "exchange_name"

    def test_ecoinvent_processes_score_by_location_then_glo_then_plain(self, water):
        river = FID(_bio("river"))
        assert water.factor(river, FID((EI, "ei_fr"))) == (6.98, "regional")
        assert water.factor(river, FID((EI, "ei_row"))) == (42.95, "glo")
        assert water.factor(FID(_bio("well")), FID((EI, "ei_fr"))) == (6.98, "regional")
        assert water.factor(FID(_bio("release_lt")), FID((EI, "ei_row"))) == (0.0, "glo")

    def test_a_row_made_for_one_region_scores_in_that_region(self, water):
        assert water.factor(FID(_bio("release@FR")), FID((EI, "ei_row"))) == (-6.97, "regional")

    def test_flows_the_method_does_not_characterise_score_zero(self, water):
        assert water.factor(FID(_bio("evap")), FID((EI, "ei_fr"))) == (0.0, "not_characterised")
        assert water.factor(FID(_bio("co2")), FID((AGB, "agb_a"))) == (0.0, "not_characterised")
        assert FID(_bio("evap")) not in water.flows
        assert water.flows[FID(_bio("well"))] == WaterFlow("Raw", "in ground", "Water, well", "")

    def test_product_datasets_and_rebuilt_exchanges_are_not_read_as_exchanges(self, water):
        datasets = {dataset for _, dataset in water.exchange_factors}
        assert FID((AGB, "p")) not in datasets
        assert FID((AGB, "agb_r")) not in datasets


def _matrix(rows: list[int], cols: list[int], dense: list[list[float]]) -> BuiltMatrix:
    return BuiltMatrix(
        matrix=sp.csr_matrix(np.array(dense, dtype=float)),
        row_id_to_idx={rid: i for i, rid in enumerate(rows)},
        col_id_to_idx={cid: j for j, cid in enumerate(cols)},
    )


class TestCorrection:
    def test_q_at_b_plus_the_correction_is_simapros_score(self, water):
        river, release_lt, evap = (FID(_bio(c)) for c in ("river", "release_lt", "evap"))
        a, row = FID((AGB, "agb_a")), FID((EI, "ei_row"))
        b = _matrix([river, release_lt, evap], [a, row], [[2.0, 1.0], [1.0, 0.5], [3.0, 2.0]])
        tech = _matrix([1, 2], [a, row], [[1.0, 0.0], [0.0, 1.0]])
        global_cf = pd.DataFrame({"flow_id": [evap], "cf": [42.95]})

        result = water.correction(biosphere=b, technosphere=tech, global_cf=global_cf)

        q = np.array([0.0, 0.0, 42.95])
        score = q @ b.matrix.toarray() + result.row.toarray()[0]
        simapro_a = 2.0 * 6.98 + 1.0 * -42.95 + 3.0 * 0.0
        simapro_row = 1.0 * 42.95 + 0.5 * 0.0 + 2.0 * 0.0
        assert score == pytest.approx([simapro_a, simapro_row])
        assert dict(result.counts) == {
            "exchange_name": 2,
            "glo": 2,
            "not_characterised": 2,
        }

    def test_a_flow_listed_twice_adds_up_as_in_the_packages_q(self, water):
        """The correction is taken against the package's own ``Q``, which
        adds up a flow's factors when the method lists it twice."""
        river, evap = FID(_bio("river")), FID(_bio("evap"))
        row = FID((EI, "ei_row"))
        b = _matrix([river, evap], [row], [[1.0], [2.0]])
        tech = _matrix([1], [row], [[1.0]])
        global_cf = pd.DataFrame({"flow_id": [evap, evap], "cf": [20.0, 22.95]})

        result = water.correction(biosphere=b, technosphere=tech, global_cf=global_cf)

        q = CharacterizationBuilder().build(global_cf, b)
        score = (q @ b.matrix).toarray()[0] + result.row.toarray()[0]
        assert score == pytest.approx([1.0 * 42.95 + 2.0 * 0.0])

    def test_rows_scored_on_neither_side_are_left_alone(self, water):
        co2 = FID(_bio("co2"))
        a = FID((AGB, "agb_a"))
        b = _matrix([co2], [a], [[5.0]])
        tech = _matrix([1], [a], [[1.0]])
        result = water.correction(
            biosphere=b, technosphere=tech, global_cf=pd.DataFrame({"flow_id": [], "cf": []})
        )
        assert result.row.nnz == 0
        assert dict(result.counts) == {}


def test_reads_the_csv_name_where_the_snapshotter_keeps_it():
    from transforms.regional_source_name_snapshotter import RegionalSourceNameSnapshotter

    assert SimaProWaterUse.SOURCE_NAME_KEY == RegionalSourceNameSnapshotter.FIELD
