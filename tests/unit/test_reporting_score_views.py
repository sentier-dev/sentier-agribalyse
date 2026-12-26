"""Unit tests for the M4 dashboard score views (spec §5).

* ``EmissionViewCsvEmitter`` — View 1: absolute per-product × per-method
  scores in the dashboard's short-column layout.
* ``CrossVersionCsvEmitter`` — View 2: AGB 4.0 vs AGB 3.2 %Δ joined on
  CIQUAL code, plus an added/dropped product manifest.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from reporting.score_views import (
    Catalog40NameResolver,
    CrossVersionCsvEmitter,
    EmissionViewCsvEmitter,
    UnreferencedCiqualFinder,
)


def _scores_df(rows: list[dict]) -> pd.DataFrame:
    base = {
        "Code AGB": "1",
        "Code CIQUAL": "1",
        "Nom du Produit": "Produit",
        "LCI Name": "Product, at consumer",
        "mapped": True,
        "computed_climate change": 1.0,
        "computed_water use": 2.0,
    }
    return pd.DataFrame([{**base, **r} for r in rows])


class TestEmissionViewCsvEmitter:
    def test_emits_absolute_scores_in_short_columns(self, tmp_path: Path):
        out = tmp_path / "emissions.csv"
        df = _scores_df(
            [
                {
                    "Code CIQUAL": "12112",
                    "computed_climate change": 4.448,
                    "computed_water use": 0.111,
                },
            ]
        )
        EmissionViewCsvEmitter(out_path=out).emit(df)
        got = pd.read_csv(out)
        assert "climate" in got.columns and "water" in got.columns
        row = got.iloc[0]
        assert row["climate"] == pytest.approx(4.448)
        assert row["water"] == pytest.approx(0.111)

    def test_unmapped_rows_are_excluded(self, tmp_path: Path):
        out = tmp_path / "emissions.csv"
        df = _scores_df(
            [
                {"Code CIQUAL": "1", "mapped": True},
                {"Code CIQUAL": "2", "mapped": False},
            ]
        )
        EmissionViewCsvEmitter(out_path=out).emit(df)
        got = pd.read_csv(out)
        assert len(got) == 1

    def test_missing_method_column_yields_blank(self, tmp_path: Path):
        out = tmp_path / "emissions.csv"
        df = _scores_df([{"Code CIQUAL": "1"}]).drop(columns=["computed_water use"])
        EmissionViewCsvEmitter(out_path=out).emit(df)
        got = pd.read_csv(out)
        assert pd.isna(got.iloc[0]["water"])


class TestCrossVersionCsvEmitter:
    def test_joins_on_ciqual_and_emits_pct_delta(self, tmp_path: Path):
        out = tmp_path / "cross_version.csv"
        meta = tmp_path / "cross_version_meta.json"
        v40 = _scores_df(
            [{"Code CIQUAL": "12112", "computed_climate change": 4.0, "computed_water use": 3.0}]
        )
        v32 = _scores_df(
            [{"Code CIQUAL": "12112", "computed_climate change": 5.0, "computed_water use": 3.0}]
        )
        CrossVersionCsvEmitter(out_path=out, meta_path=meta).emit(v40, v32)
        got = pd.read_csv(out)
        row = got.iloc[0]
        assert row["climate"] == pytest.approx(-20.0)  # (4-5)/|5| * 100
        assert row["water"] == pytest.approx(0.0)

    def test_both_near_zero_collapses_to_zero(self, tmp_path: Path):
        """Both versions far below the method's scale → Δ = 0, not noise %.

        The per-method threshold is 1% of the median |3.2 baseline|
        (``NearZeroFloor`` semantics). Median climate baseline here is 5.0
        (thr 0.05); the 1e-4 → 3e-4 pair is numerical noise."""
        out = tmp_path / "cross_version.csv"
        meta = tmp_path / "cross_version_meta.json"
        v40 = _scores_df(
            [
                {"Code CIQUAL": "1", "computed_climate change": 3e-4},
                {"Code CIQUAL": "2", "computed_climate change": 4.0},
                {"Code CIQUAL": "3", "computed_climate change": 6.0},
            ]
        )
        v32 = _scores_df(
            [
                {"Code CIQUAL": "1", "computed_climate change": 1e-4},
                {"Code CIQUAL": "2", "computed_climate change": 5.0},
                {"Code CIQUAL": "3", "computed_climate change": 5.0},
            ]
        )
        CrossVersionCsvEmitter(out_path=out, meta_path=meta).emit(v40, v32)
        got = pd.read_csv(out).set_index("code")
        assert got.loc[1, "climate"] == pytest.approx(0.0)
        assert got.loc[2, "climate"] == pytest.approx(-20.0)
        manifest = json.loads(meta.read_text())
        assert manifest["suppressed"]["climate"]["near_zero"] == 1

    def test_fold_change_beyond_cap_blanks_the_cell(self, tmp_path: Path):
        """|%Δ| > 1000% → the percentage lens is broken (Pastis cc_luc
        +23,000% class); blank the cell and count it in the manifest. The
        absolute-emissions view carries the real signal."""
        out = tmp_path / "cross_version.csv"
        meta = tmp_path / "cross_version_meta.json"
        v40 = _scores_df(
            [
                {"Code CIQUAL": "1", "computed_climate change": 0.47},
                {"Code CIQUAL": "2", "computed_climate change": 4.0},
            ]
        )
        v32 = _scores_df(
            [
                {"Code CIQUAL": "1", "computed_climate change": 0.002},
                {"Code CIQUAL": "2", "computed_climate change": 5.0},
            ]
        )
        CrossVersionCsvEmitter(out_path=out, meta_path=meta).emit(v40, v32)
        got = pd.read_csv(out).set_index("code")
        assert pd.isna(got.loc[1, "climate"])
        assert got.loc[2, "climate"] == pytest.approx(-20.0)
        manifest = json.loads(meta.read_text())
        assert manifest["suppressed"]["climate"]["fold_capped"] == 1

    def test_carries_per_version_names(self, tmp_path: Path):
        """The cross-version view names both sides of the join: the 4.0
        product/LCI names stay in ``name``/``mapped_to`` (shared parser
        vocabulary) and the 3.2 counterparts land in ``name_32``/
        ``mapped_to_32`` so the dashboard can show what each version
        actually scored."""
        out = tmp_path / "cross_version.csv"
        meta = tmp_path / "cross_version_meta.json"
        v40 = _scores_df(
            [
                {
                    "Code CIQUAL": "12112",
                    "Nom du Produit": "Lait 4.0",
                    "LCI Name": "Cow milk, 4.0 process",
                }
            ]
        )
        v32 = _scores_df(
            [
                {
                    "Code CIQUAL": "12112",
                    "Nom du Produit": "Lait 3.2",
                    "LCI Name": "Cow milk, 3.2 process",
                }
            ]
        )
        CrossVersionCsvEmitter(out_path=out, meta_path=meta).emit(v40, v32)
        got = pd.read_csv(out)
        row = got.iloc[0]
        assert row["name"] == "Lait 4.0"
        assert row["mapped_to"] == "Cow milk, 4.0 process"
        assert row["name_32"] == "Lait 3.2"
        assert row["mapped_to_32"] == "Cow milk, 3.2 process"

    def test_manifest_lists_added_and_dropped_products(self, tmp_path: Path):
        out = tmp_path / "cross_version.csv"
        meta = tmp_path / "cross_version_meta.json"
        v40 = _scores_df(
            [
                {"Code CIQUAL": "1", "Nom du Produit": "Both"},
                {"Code CIQUAL": "2", "Nom du Produit": "OnlyIn40"},
            ]
        )
        v32 = _scores_df(
            [
                {"Code CIQUAL": "1", "Nom du Produit": "Both"},
                {"Code CIQUAL": "3", "Nom du Produit": "OnlyIn32"},
            ]
        )
        CrossVersionCsvEmitter(out_path=out, meta_path=meta).emit(v40, v32)
        manifest = json.loads(meta.read_text())
        assert manifest["n_common"] == 1
        assert manifest["only_in_40"] == [{"ciqual": "2", "name": "OnlyIn40"}]
        assert manifest["only_in_32"] == [{"ciqual": "3", "name": "OnlyIn32"}]
        got = pd.read_csv(out)
        assert len(got) == 1  # only the joined product carries deltas

    def test_finder_returns_products_missing_from_score_set(self):
        catalog = pd.DataFrame(
            [
                {
                    "database": "agb",
                    "code": "a",
                    "type": "product",
                    "name": "Apple | at consumer {FR} [Ciqual code: 13050] U",
                },
                {
                    "database": "agb",
                    "code": "b",
                    "type": "product",
                    "name": "New thing | at consumer {FR} [Ciqual code: 99999] U",
                },
                {
                    "database": "agb",
                    "code": "c",
                    "type": "process",
                    "name": "Ignored process [Ciqual code: 88888]",
                },
                {"database": "agb", "code": "d", "type": "product", "name": "No ciqual product"},
            ]
        )
        found = UnreferencedCiqualFinder().find(catalog, scored_ciquals={"13050"})
        assert found["ciqual"].tolist() == ["99999"]
        assert found.iloc[0]["code"] == "b"

    def test_leading_zeros_do_not_make_a_scored_product_unreferenced(self):
        """The 4.0 catalog tags the new juices ``[Ciqual code: 0001]`` while
        the backtest (CIQUAL column of ADEME's sheet) scored them as ``1``: the same
        product must not be scored twice (duplicate emission rows, a view
        key without a decomp file)."""
        catalog = pd.DataFrame(
            [
                {
                    "database": "agb40",
                    "code": "a",
                    "type": "product",
                    "name": "Beetroot juice | at consumer {FR} [Ciqual code: 0001] U",
                },
            ]
        )
        found = UnreferencedCiqualFinder().find(catalog, scored_ciquals={"1"})
        assert found.empty

    def test_zero_baseline_yields_blank_not_inf(self, tmp_path: Path):
        out = tmp_path / "cross_version.csv"
        meta = tmp_path / "cross_version_meta.json"
        v40 = _scores_df([{"Code CIQUAL": "1", "computed_climate change": 4.0}])
        v32 = _scores_df([{"Code CIQUAL": "1", "computed_climate change": 0.0}])
        CrossVersionCsvEmitter(out_path=out, meta_path=meta).emit(v40, v32)
        got = pd.read_csv(out)
        assert pd.isna(got.iloc[0]["climate"])


class TestCatalog40NameResolver:
    """The backtest keeps the ADEME reference's 3.2 ``LCI Name`` on every
    row; the 4.0 process it actually scored is only identified by
    ``product_db``/``product_code``. The resolver rewrites ``LCI Name``
    to the registry catalog's name for that key so the dashboard shows
    the genuine 4.0 process name."""

    CATALOG = pd.DataFrame(
        [
            {
                "database": "agb40",
                "code": "abc",
                "name": "Beetroot juice | Ambient (long) | at consumer {FR} [Ciqual code: 0001] U",
            }
        ]
    )

    def test_rewrites_lci_name_from_catalog(self):
        scores = _scores_df(
            [
                {
                    "Code CIQUAL": "1",
                    "LCI Name": "Beetroot juice, pure juice",
                    "product_db": "agb40",
                    "product_code": "abc",
                }
            ]
        )
        got = Catalog40NameResolver(catalog=self.CATALOG).apply(scores)
        assert got.iloc[0]["LCI Name"].startswith("Beetroot juice | Ambient")
        # Input is not mutated.
        assert scores.iloc[0]["LCI Name"] == "Beetroot juice, pure juice"

    def test_rows_without_catalog_entry_keep_their_name(self):
        scores = _scores_df(
            [
                {
                    "Code CIQUAL": "2",
                    "LCI Name": "Unknown thing",
                    "product_db": "agb40",
                    "product_code": "nope",
                }
            ]
        )
        got = Catalog40NameResolver(catalog=self.CATALOG).apply(scores)
        assert got.iloc[0]["LCI Name"] == "Unknown thing"

    def test_rows_without_product_key_columns_pass_through(self):
        scores = _scores_df([{"Code CIQUAL": "3", "LCI Name": "No key cols"}])
        got = Catalog40NameResolver(catalog=self.CATALOG).apply(scores)
        assert got.iloc[0]["LCI Name"] == "No key cols"
