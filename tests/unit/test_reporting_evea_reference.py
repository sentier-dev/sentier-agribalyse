"""Unit tests for the EVEA official 4.0 synthese reader (licensed-local
xlsx -> backtest-scores-shaped frame) and the vs-EVEA view emitter."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from reporting.evea_reference import Evea40ReferenceScores
from reporting.score_views import VsEveaCsvEmitter

LABELS = [
    "Impact category",
    "Acidification",
    "Climate change",
    "Climate change - Biogenic",
    "Climate change - Fossil",
    "Climate change - Land use and LU change",
    "Ecotoxicity, freshwater",
    "Ecotoxicity, freshwater - inorganics",
    "Ecotoxicity, freshwater - organics",
    "Particulate matter",
    "Eutrophication, marine",
    "Eutrophication, freshwater",
    "Eutrophication, terrestrial",
    "Human toxicity, cancer",
    "Human toxicity, cancer - inorganics",
    "Human toxicity, cancer - organics",
    "Human toxicity, non-cancer",
    "Human toxicity, non-cancer - inorganics",
    "Human toxicity, non-cancer - organics",
    "Ionising radiation",
    "Land use",
    "Ozone depletion",
    "Photochemical ozone formation",
    "Resource use, fossils",
    "Resource use, minerals and metals",
    "Water use",
    "Single Score",
]


def _write_synthese_xlsx(path: Path, rows: list[list]) -> None:
    """EVEA's final layout (``Impacts AGB40 final.xlsx``, 2026-10-20): one
    sheet ``Compil AGB4.0``; row 0 = impact-category labels, row 1 = units,
    then one row per product: the full 4.0 process name (which carries the
    ``[Ciqual code: N]`` token) followed by the 26 values."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Compil AGB4.0"
    ws.append(LABELS)
    ws.append(["Unit"] + ["u"] * (len(LABELS) - 1))
    for r in rows:
        ws.append(r)
    wb.save(path)


def _row(name: str, scores: dict[str, float]) -> list:
    row: list = [name] + [0.0] * (len(LABELS) - 1)
    for label, val in scores.items():
        row[LABELS.index(label)] = val
    return row


def _name(stem: str, agb: str) -> str:
    return f"{stem} | Ambient (long) | Pack proxy | No preparation | at consumer {{FR}} [Ciqual code: {agb}] U"


class TestEvea40ReferenceScores:
    def test_reads_xlsx_into_backtest_scores_shape(self, tmp_path: Path):
        xlsx = tmp_path / "evea.xlsx"
        _write_synthese_xlsx(
            xlsx,
            [
                _row(
                    _name("Pastis (anise-flavoured spirit)", "1000"),
                    {"Climate change": 4.5337, "Water use": 1.2976},
                ),
                _row("", {}),  # blank row is skipped
                _row("Some note without a ciqual token", {}),  # junk row is skipped
            ],
        )
        df = Evea40ReferenceScores(path=xlsx).read()
        assert len(df) == 1
        row = df.iloc[0]
        assert row["Code AGB"] == "1000"
        assert row["Code CIQUAL"] == "1000"
        assert row["Nom du Produit"] == "Pastis (anise-flavoured spirit)"
        assert row["LCI Name"] == _name("Pastis (anise-flavoured spirit)", "1000")
        assert row["mapped"] == True  # noqa: E712
        assert row["computed_climate change"] == pytest.approx(4.5337)
        assert row["computed_water use"] == pytest.approx(1.2976)
        assert row["computed_climate change: fossil"] == pytest.approx(0.0)

    def test_every_pipeline_method_is_mapped_from_a_label(self, tmp_path: Path):
        from reporting.backtest_dashboard_csv import BacktestPass1Emitter

        xlsx = tmp_path / "evea.xlsx"
        _write_synthese_xlsx(xlsx, [_row(_name("A", "1"), dict.fromkeys(LABELS[1:], 1.0))])
        df = Evea40ReferenceScores(path=xlsx).read()
        for long in BacktestPass1Emitter.LONG_TO_SHORT:
            assert df.iloc[0][f"computed_{long}"] == pytest.approx(1.0), long
        # sub-indicators and the single score are not pipeline methods
        assert not [c for c in df.columns if "inorganics" in c or "Single" in c]

    def test_duplicate_code_agb_keeps_first(self, tmp_path: Path):
        xlsx = tmp_path / "evea.xlsx"
        _write_synthese_xlsx(
            xlsx,
            [
                _row(_name("A", "1000"), {"Climate change": 1.0}),
                _row(_name("B", "1000"), {"Climate change": 2.0}),
            ],
        )
        df = Evea40ReferenceScores(path=xlsx).read()
        assert len(df) == 1
        assert df.iloc[0]["Nom du Produit"] == "A"

    def test_rows_without_any_method_value_are_dropped(self, tmp_path: Path):
        xlsx = tmp_path / "evea.xlsx"
        _write_synthese_xlsx(
            xlsx,
            [
                _row(_name("A", "1000"), {"Climate change": 1.0}),
                [_name("B", "1001")] + [None] * (len(LABELS) - 1),  # token, no values
                [_name("C", "1002")] + ["n/a"] * (len(LABELS) - 1),  # token, text cells
            ],
        )
        df = Evea40ReferenceScores(path=xlsx).read()
        assert list(df["Code AGB"]) == ["1000"]

    def test_ciqual_token_is_case_insensitive_and_keeps_compound_codes(self, tmp_path: Path):
        from utils.ciqual import CIQUAL_CODE_RE

        xlsx = tmp_path / "evea.xlsx"
        lower = _name("A", "9341_1_2").replace("Ciqual code", "ciqual code")
        _write_synthese_xlsx(xlsx, [_row(lower, {"Climate change": 1.0})])
        df = Evea40ReferenceScores(path=xlsx).read()
        assert df.iloc[0]["Code AGB"] == "9341_1_2"
        assert df.iloc[0]["Code CIQUAL"] == "9341"
        assert Evea40ReferenceScores.CIQUAL_RE is CIQUAL_CODE_RE  # one regex for both sides

    def test_missing_label_raises(self, tmp_path: Path):
        import openpyxl

        xlsx = tmp_path / "evea.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Compil AGB4.0"
        ws.append(["Impact category", "Climate change"])
        ws.append(["Unit", "kg CO2 eq"])
        ws.append([_name("A", "1"), 1.0])
        wb.save(xlsx)
        with pytest.raises(ValueError, match="Water use"):
            Evea40ReferenceScores(path=xlsx).read()


class TestVsEveaCsvEmitter:
    def test_emits_pct_delta_vs_official_with_baseline_names(self, tmp_path: Path):
        ours = pd.DataFrame(
            [
                {
                    "Code CIQUAL": "1000",
                    "Nom du Produit": "Pastis",
                    "LCI Name": "Pastis | at consumer (ours)",
                    "mapped": True,
                    "computed_climate change": 4.548,
                }
            ]
        )
        evea = pd.DataFrame(
            [
                {
                    "Code CIQUAL": "1000",
                    "Nom du Produit": "Pastis",
                    "LCI Name": "Pastis (anise-flavoured spirit)",
                    "mapped": True,
                    "computed_climate change": 4.534,
                }
            ]
        )
        out = tmp_path / "vs_evea.csv"
        meta = tmp_path / "vs_evea_meta.json"
        VsEveaCsvEmitter(out_path=out, meta_path=meta).emit(ours, evea)
        got = pd.read_csv(out)
        row = got.iloc[0]
        assert row["climate"] == pytest.approx((4.548 - 4.534) / 4.534 * 100, abs=1e-3)
        assert row["mapped_to"] == "Pastis | at consumer (ours)"
        assert row["mapped_to_32"] == "Pastis (anise-flavoured spirit)"
        manifest = json.loads(meta.read_text())
        assert "EVEA" in manifest["baseline"]


class TestEvea40ReferenceScoresTwins:
    def test_keeps_code_agb_and_both_twins_of_a_duplicated_ciqual(self, tmp_path: Path):
        """EVEA lists twin products under one CIQUAL code with suffixed tokens
        (``[Ciqual code: 1029_1]`` / ``1029_2``); both rows must survive with
        their Code AGB so the emitter can join on it."""
        xlsx = tmp_path / "evea.xlsx"
        _write_synthese_xlsx(
            xlsx,
            [
                _row(_name("Plant-based cheese, sliced", "1029_1"), {"Climate change": 2.558}),
                _row(_name("Plant-based cheese, block", "1029_2"), {"Climate change": 2.286}),
            ],
        )
        df = Evea40ReferenceScores(path=xlsx).read()
        assert list(df["Code AGB"]) == ["1029_1", "1029_2"]
        assert list(df["Code CIQUAL"]) == ["1029", "1029"]


def _ours(agb: str, ciqual: str, lci: str, climate: float) -> dict:
    return {
        "Code AGB": agb,
        "Code CIQUAL": ciqual,
        "Nom du Produit": "n",
        "LCI Name": lci,
        "mapped": True,
        "computed_climate change": climate,
    }


def _ref(agb: str, ciqual: str, lci: str, climate: float) -> dict:
    return {
        "Code AGB": agb,
        "Code CIQUAL": ciqual,
        "Nom du Produit": "n",
        "LCI Name": lci,
        "mapped": True,
        "computed_climate change": climate,
    }


class TestVsEveaCsvEmitterTwins:
    def _emit(self, tmp_path: Path, ours: list[dict], ref: list[dict]):
        out = tmp_path / "vs_evea.csv"
        meta = tmp_path / "vs_evea_meta.json"
        VsEveaCsvEmitter(out_path=out, meta_path=meta).emit(pd.DataFrame(ours), pd.DataFrame(ref))
        return pd.read_csv(out, dtype={"code": str}), json.loads(meta.read_text())

    def test_twins_join_on_code_agb_not_ciqual(self, tmp_path: Path):
        got, _ = self._emit(
            tmp_path,
            [
                _ours("1029_1", "1029", "sliced | at consumer", 2.0),
                _ours("1029_2", "1029", "block | at consumer", 3.0),
            ],
            [_ref("1029_1", "1029", "sliced", 2.0), _ref("1029_2", "1029", "block", 3.0)],
        )
        assert len(got) == 2
        assert list(got["code"]) == ["1029_1", "1029_2"]
        assert got["climate"].tolist() == pytest.approx([0.0, 0.0])

    def test_unsuffixed_ours_matches_the_twin_with_the_same_lci_name(self, tmp_path: Path):
        got, meta = self._emit(
            tmp_path,
            [_ours("26035", "26035", "Sardine, canned, drained", 4.0)],
            [
                _ref("26035_1", "26035", "Sardine, canned, drained", 4.0),
                _ref("26035_2", "26035", "Sardine, canned", 2.6),
            ],
        )
        assert len(got) == 1
        assert got.iloc[0]["climate"] == pytest.approx(0.0)
        assert got.iloc[0]["mapped_to_32"] == "Sardine, canned, drained"
        assert meta["twins"]["lci_matched"] == ["26035"]

    def test_unsuffixed_ours_without_lci_match_is_left_unmatched(self, tmp_path: Path):
        """No EVEA twin shares our LCI name (shrimp 'cooked' vs 'cooked at
        plant' / 'pan fried'): comparing against an arbitrary twin produced
        the +84 % / +104 % shrimp artefacts, so the product is reported as
        unmatched instead."""
        got, meta = self._emit(
            tmp_path,
            [_ours("10007", "10007", "Shrimp, cooked", 22.0), _ours("1000", "1000", "Pastis", 4.6)],
            [
                _ref("10007_1", "10007", "Shrimp, cooked at plant", 12.0),
                _ref("10007_2", "10007", "Shrimp, pan fried", 24.0),
                _ref("1000", "1000", "Pastis", 4.6),
            ],
        )
        assert list(got["code"]) == ["1000"]
        assert meta["twins"]["unmatched"] == [
            {"code": "10007", "evea_codes": ["10007_1", "10007_2"]}
        ]
        assert "10007" in [e["ciqual"] for e in meta["only_in_40"]]


class TestVsEveaCsvEmitterSeasonalTwins:
    def test_suffixed_ours_without_a_matching_evea_twin_is_left_unmatched(self, tmp_path: Path):
        """EVEA's sheet lists ``Tomato, raw`` once (``20047_1``); our export
        also carries the in-season / off-season variants ``20047_2`` /
        ``20047_3``. Falling back to the single same-CIQUAL row would
        compare the seasonal variants against the annual mix (-71 %, +341 %
        cc_luc artefacts). A CIQUAL fallback is only valid when the LCI
        names agree; otherwise the product is reported as unmatched."""
        out, meta_p = tmp_path / "v.csv", tmp_path / "m.json"
        VsEveaCsvEmitter(out_path=out, meta_path=meta_p).emit(
            pd.DataFrame(
                [
                    _ours("20047_1", "20047", "Tomato, raw", 2.26),
                    _ours("20047_2", "20047", "Tomato, in season, raw", 0.65),
                    _ours("9341_1", "9341", "Quinoa, cooked", 1.19),
                ]
            ),
            pd.DataFrame(
                [
                    _ref("20047_1", "20047", "Tomato, raw", 2.26),
                    _ref("9341", "9341", "Quinoa, cooked", 1.19),
                ]
            ),
        )
        df = pd.read_csv(out, dtype={"code": str})
        assert df["code"].tolist() == ["20047_1", "9341_1"]  # 9341_1 <-> 9341 via equal LCI name
        meta = json.loads(meta_p.read_text())
        assert meta["twins"]["unmatched"] == [{"code": "20047_2", "evea_codes": ["20047_1"]}]
        assert "20047_2" in [e["ciqual"] for e in meta["only_in_40"]]


class TestVsEveaCsvEmitterLeadingZeros:
    def test_backtest_code_1_joins_evea_code_0001_and_keeps_our_code(self, tmp_path: Path):
        """Backtest rows carry the 3.2 reference key (``1``), EVEA's sheet and
        the 4.0 catalog write ``0001``; both name the same product. The join
        normalises leading zeros and the CSV keeps OUR code (it is the decomp
        filename stem, ``1.json``)."""
        out, meta_p = tmp_path / "v.csv", tmp_path / "m.json"
        VsEveaCsvEmitter(out_path=out, meta_path=meta_p).emit(
            pd.DataFrame([_ours("1", "1", "Beetroot juice, pure juice", 0.64)]),
            pd.DataFrame([_ref("0001", "0001", "Beetroot juice, pure juice", 0.64)]),
        )
        df = pd.read_csv(out, dtype={"code": str})
        assert df["code"].tolist() == ["1"]
        assert df.iloc[0]["climate"] == pytest.approx(0.0)
        meta = json.loads(meta_p.read_text())
        assert meta["only_in_40"] == [] and meta["only_in_32"] == []
