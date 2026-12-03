"""Unit tests for the EVEA library name/identity collision audit."""

from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd
import pytest
from scipy import sparse as sp

from reporting.evea_collisions import (
    ActivityKind,
    AdjointScorer,
    Collision,
    CollisionDetector,
    CopiedBlock,
    CopiedBlockScanner,
    CopyName,
    EveaDelta,
    ForegroundRerouter,
    ProductNoteWriter,
)

ACT_RoW = "11111111-1111-1111-1111-111111111111"
ACT_IN = "22222222-2222-2222-2222-222222222222"
PROD_BW = "33333333-3333-3333-3333-333333333333"


def _md5(a: str, p: str) -> str:
    return hashlib.md5((a + p).encode()).hexdigest()


def _csv(blocks: list[str]) -> str:
    head = "{SimaPro 10.2.0.3}\r\n{processes}\r\n\r\n"
    return head + "".join(blocks)


def _block(identifier: str, product_line: str, comment: str, section: str = "Products") -> str:
    return (
        "Process\r\n\r\nCategory type\r\nwaste treatment\r\n\r\n"
        f"Process identifier\r\n{identifier}\r\n\r\n"
        f"Comment\r\n{comment}\r\n\r\n"
        f"{section}\r\n{product_line}\r\n\r\n"
        "Resources\r\nCoal, hard;in ground;kg;1;Undefined;0;0;0;\r\n\r\nEnd\r\n\r\n"
    )


@pytest.fixture
def catalog() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "code": [_md5(ACT_RoW, PROD_BW), _md5(ACT_IN, PROD_BW), "c-elec-mkt", "c-elec-wi"],
            "name": [
                "market for biowaste",
                "market for biowaste",
                "market for electricity, medium voltage",
                "electricity, from municipal waste incineration to generic market for "
                "electricity, medium voltage",
            ],
            "reference_product": ["biowaste", "biowaste", "electricity, medium voltage"] * 1
            + ["electricity, medium voltage"],
            "location": ["RoW", "IN", "GR", "GR"],
        }
    )


class TestCopiedBlockScanner:
    def test_reads_identifier_name_and_source_uuids_of_copied_blocks_only(self, tmp_path):
        path = tmp_path / "wei.csv"
        path.write_bytes(
            _csv(
                [
                    _block(
                        "TraiEVEA0001",
                        "Biowaste {RoW}| market for | Cut-off, S - Copied from Ecoinvent U;kg;1;100;",
                        f"Original name ...Source: {ACT_IN}_{PROD_BW}Other text",
                        section="Waste treatment",
                    ),
                    _block(
                        "AGRIBALU0002",
                        "Apple, at farm {FR} U;kg;1;100;not defined;Food;",
                        "AGB dataset",
                    ),
                ]
            ).encode("latin-1")
        )
        blocks = CopiedBlockScanner(path=path).scan()
        assert blocks == [
            CopiedBlock(
                identifier="TraiEVEA0001",
                sp_name="Biowaste {RoW}| market for | Cut-off, S - Copied from Ecoinvent U",
                activity_uuid=ACT_IN,
                product_uuid=PROD_BW,
            )
        ]
        assert blocks[0].ei_code == _md5(ACT_IN, PROD_BW)

    def test_block_without_source_uuids_has_no_code(self):
        b = CopiedBlock(identifier="x", sp_name="y", activity_uuid="", product_uuid="")
        assert b.ei_code is None


class TestCopyName:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            (
                "Biowaste {RoW}| market for | Cut-off, S - Copied from Ecoinvent U",
                ("Biowaste", "RoW", "market for"),
            ),
            (
                "Electricity, medium voltage {Europe without Switzerland}| market group for | "
                "Cut-off, S - Copied from Ecoinvent U",
                ("Electricity, medium voltage", "Europe without Switzerland", "market group for"),
            ),
        ],
    )
    def test_parse(self, name, expected):
        assert CopyName.parse(name) == expected

    def test_parse_rejects_non_ecoinvent_names(self):
        assert CopyName.parse("Apple, at farm {FR} U") is None


class TestActivityKind:
    @pytest.mark.parametrize(
        ("name", "kind"),
        [
            ("market for biowaste", "market"),
            ("market group for electricity, medium voltage", "group"),
            ("electricity, from municipal waste incineration to generic market for x", "other"),
        ],
    )
    def test_of(self, name, kind):
        assert ActivityKind.of(name) == kind


class TestCollisionDetector:
    def test_location_mismatch_is_a_collision_with_unique_intended_target(self, catalog):
        block = CopiedBlock(
            "id1",
            "Biowaste {RoW}| market for | Cut-off, S - Copied from Ecoinvent U",
            ACT_IN,
            PROD_BW,
        )
        [col] = CollisionDetector(catalog=catalog).detect([block])
        assert col == Collision(
            sp_name=block.sp_name,
            intended_code=_md5(ACT_RoW, PROD_BW),
            actual_code=_md5(ACT_IN, PROD_BW),
            intended_label="market for biowaste {RoW}",
            actual_label="market for biowaste {IN}",
        )

    def test_market_name_holding_a_non_market_dataset_is_a_collision(self, catalog):
        cat = catalog.copy()
        cat.loc[cat.code == "c-elec-wi", "code"] = "wi"
        block = CopiedBlock(
            "id2", "Electricity, medium voltage {GR}| market for | Cut-off, S", "a", "p"
        )
        detector = CollisionDetector(catalog=cat)
        detector_code = {"id2": "wi"}
        [col] = detector.detect([block], code_of=detector_code.get)
        assert col.intended_code == "c-elec-mkt"
        assert col.actual_label.startswith("electricity, from municipal waste incineration")

    def test_consistent_copy_is_not_a_collision(self, catalog):
        block = CopiedBlock(
            "id3",
            "Biowaste {IN}| market for | Cut-off, S - Copied from Ecoinvent U",
            ACT_IN,
            PROD_BW,
        )
        assert CollisionDetector(catalog=catalog).detect([block]) == []

    def test_unknown_identity_is_skipped(self, catalog):
        block = CopiedBlock("id4", "Biowaste {RoW}| market for | Cut-off, S", "zz", "yy")
        assert CollisionDetector(catalog=catalog).detect([block]) == []


class TestForegroundRerouter:
    def test_moves_foreground_inputs_only(self):
        # rows/cols: 0 = foreground product, 1 = intended ei, 2 = actual ei, 3 = ei consumer
        a = sp.csr_matrix(
            np.array(
                [
                    [1.0, 0.0, 0.0, 0.0],
                    [-2.0, 1.0, 0.0, -5.0],
                    [0.0, 0.0, 1.0, 0.0],
                    [0.0, 0.0, 0.0, 1.0],
                ]
            )
        )
        out = ForegroundRerouter(foreground_cols=np.array([True, False, False, False])).reroute(
            a, from_row=1, to_row=2
        )
        dense = out.toarray()
        assert dense[1, 0] == 0.0 and dense[2, 0] == -2.0
        assert dense[1, 3] == -5.0  # ecoinvent consumer untouched
        assert dense[1, 1] == 1.0  # diagonal untouched
        assert a.toarray()[1, 0] == -2.0  # input matrix not mutated


class TestAdjointScorer:
    def test_matches_direct_solve(self):
        a = sp.csr_matrix(np.array([[1.0, -0.5], [-0.2, 1.0]]))
        b = sp.csr_matrix(np.array([[1.0, 2.0], [0.0, 3.0]]))
        q = sp.csr_matrix(np.array([[2.0, 1.0]]))
        corr = sp.csr_matrix(np.array([[0.5, 0.0]]))
        y = AdjointScorer(use_pardiso=False).unit_scores(a, b, {"m": q}, {"m": corr})["m"]
        for j in range(2):
            d = np.zeros(2)
            d[j] = 1.0
            x = np.linalg.solve(a.toarray(), d)
            expected = q.toarray()[0] @ (b.toarray() @ x) + corr.toarray()[0] @ x
            assert y[j] == pytest.approx(expected)


class TestProductNoteWriter:
    def test_note_when_collision_closes_most_of_the_gap(self):
        col = Collision(
            "Biowaste {RoW}| market for | Cut-off, S",
            "i",
            "a",
            "market for biowaste {RoW}",
            "market for biowaste {IN}",
        )
        base = pd.DataFrame({"cc_bio": [-77.0, -40.0, 5.0]}, index=["15004", "x", "y"])
        after = pd.DataFrame({"cc_bio": [-1.0, -35.0, 0.0]}, index=["15004", "x", "y"])
        notes = ProductNoteWriter(threshold_pct=30.0).notes(base, {col: after})
        assert set(notes) == {"15004"}
        text = notes["15004"]["cc_bio"]
        assert "market for biowaste {IN}" in text and "-77%" in text and "-1%" in text

    def test_picks_the_collision_with_the_largest_reduction(self):
        c1 = Collision("A {GR}| market for | Cut-off, S", "i1", "a1", "market for a {GR}", "x {GR}")
        c2 = Collision("B {ID}| market for | Cut-off, S", "i2", "a2", "market for b {ID}", "y {ID}")
        base = pd.DataFrame({"e_fw": [400.0]}, index=["1027"])
        notes = ProductNoteWriter().notes(
            base,
            {
                c1: pd.DataFrame({"e_fw": [0.0]}, index=["1027"]),
                c2: pd.DataFrame({"e_fw": [390.0]}, index=["1027"]),
            },
        )
        assert "x {GR}" in notes["1027"]["e_fw"]


class TestEveaDelta:
    def test_signed_pct_with_near_zero_floor_and_fold_cap(self):
        ours = pd.DataFrame({"m": [2.0, 0.5, 30.0, 1e-9]}, index=["a", "b", "c", "d"])
        ref = pd.DataFrame({"m": [1.0, 1.0, 1.0, 1e-9]}, index=["a", "b", "c", "d"])
        pct = EveaDelta(factor=0.01, fold_cap_pct=1000.0).pct(ours, ref)
        assert pct.at["a", "m"] == pytest.approx(100.0)
        assert pct.at["b", "m"] == pytest.approx(-50.0)
        assert np.isnan(pct.at["c", "m"])  # +2900 % is beyond the fold cap
        assert pct.at["d", "m"] == 0.0  # both sides below the near-zero floor
