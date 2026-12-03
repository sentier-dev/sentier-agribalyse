"""Unit tests for scripts/derive_40_wo_from_w_ei.py: derive ADEME's "WO
ecoinvent" SimaPro export from the licensed "W ecoinvent" one.

Measured on the 2026-07-30 pair: the WO export is the W/EI export with every
``… - Copied from Ecoinvent U`` block renamed to its ecoinvent library name and
emptied of exchanges, and every reference to such a block rewritten to that
library name. Everything else is byte-identical."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "derive_40_wo_from_w_ei",
    Path(__file__).resolve().parents[2] / "scripts" / "derive_40_wo_from_w_ei.py",
)
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MOD
_SPEC.loader.exec_module(_MOD)

HEADER = [
    "{SimaPro 10.2.0.3}",
    "{processes}",
    "{CSV separator: Semicolon}",
    "{Selection: Selection (3)}",
    "",
]
COPIED = "Lime {RoW}| market for lime | Cut-off, S - Copied from Ecoinvent U"
LIBRARY = "Limestone, milled, loose {RoW}| market for limestone, milled, loose | Cut-off, U"
COPIED_2 = "Barley seed, for sowing {GLO}| market for | Cut-off, U - Copied from Ecoinvent U"
LIBRARY_2_COMMENT = "Barley seed, for sowing {GLO}| market for barley seed, for sowing | Cut-off, U"


def _process(
    identifier: str,
    product: str,
    *,
    comment: str = "",
    refs=(),
    resources=(),
    params=(),
    air=("Carbon dioxide, fossil;;kg;1;Undefined;0;0;0;",),
    products=(),
):
    lines = [
        "Process",
        "",
        "Category type",
        "material",
        "",
        "Process identifier",
        identifier,
        "",
        "Type",
        "System",
        "",
        "Process name",
        "market for lime RoW",
        "",
        "Status",
        "",
        "",
        "Comment",
        comment,
        "",
        "Products",
        f"{product};kg;1;100;Compost;Others\\Copied from Ecoinvent;",
        *products,
        "",
        "Avoided products",
        "",
        "Resources",
        *resources,
        "",
        "Materials/fuels",
        *refs,
        "",
        "Electricity/heat",
        "",
        "Emissions to air",
        *air,
        "",
        "Waste to treatment",
        "",
        "Input parameters",
        *params,
        "",
        "End",
        "",
    ]
    return lines


def _write(path: Path, lines: list[str]) -> None:
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("latin-1"))


def _read_lines(path: Path) -> list[str]:
    return path.read_bytes().decode("latin-1").split("\r\n")


@pytest.fixture
def w_ei(tmp_path: Path) -> Path:
    lines = (
        HEADER
        + _process(
            "AGRIBALU000000003100001",
            "Bread, at plant {FR} U",
            refs=[
                f"{COPIED};kg;0,5;Undefined;0;0;0;",
                "Flour, at plant {FR} U;kg;1;Undefined;0;0;0;",
            ],
            params=["Packaging_Weight;0,03;Undefined;1;0;0;No;ratio"],
        )
        + _process(
            "AGRIBALU000000003100002",
            COPIED,
            comment="Original name from ecoinvent 3.11: Lime {RoW}| market for lime | Cut-off, S\x7fmore text",
            refs=["Something {GLO}| market for | Cut-off, U;kg;1;Undefined;0;0;0;"],
            resources=["Water, river;in water;m3;2;Undefined;0;0;0;"],
            params=["p;1;Undefined;1;0;0;No;kept"],
        )
        + _process(
            "AGRIBALU000000003100003",
            COPIED_2,
            comment=f"Original name from ecoinvent 3.11: {LIBRARY_2_COMMENT}\x7f",
        )
        + ["Units", "", "kg;Mass;1;kg", "", "End", ""]
    )
    path = tmp_path / "w_ei.csv"
    _write(path, lines)
    return path


class TestBlockRoundTrip:
    def test_parse_then_serialize_is_identity(self, w_ei: Path):
        lines = _read_lines(w_ei)
        body = lines[lines.index("Process") + 1 : lines.index("End")]
        block = _MOD.parse_block("Process", body)
        assert _MOD.serialize_block(block) == ["Process", *body, "End"]

    def test_sections_keep_raw_blank_structure(self, w_ei: Path):
        lines = _read_lines(w_ei)
        body = lines[lines.index("Process") + 1 : lines.index("End")]
        block = _MOD.parse_block("Process", body)
        status = block.section("Status")
        assert status.raw == ("", "")  # empty text value + terminator
        assert block.section("Avoided products").raw == ("",)
        assert block.product_name() == "Bread, at plant {FR} U"
        assert block.identifier() == "AGRIBALU000000003100001"


class TestLibraryNameResolver:
    def test_map_wins_over_comment(self):
        r = _MOD.LibraryNameResolver(name_map={COPIED: LIBRARY})
        assert r.resolve(COPIED, "Original name from ecoinvent 3.11: whatever | Cut-off, U") == (
            LIBRARY,
            "map",
        )

    def test_comment_rule_strips_del_marker_and_trailing_text(self):
        r = _MOD.LibraryNameResolver(name_map={})
        name, how = r.resolve(
            COPIED_2, f"Original name from ecoinvent 3.11: {LIBRARY_2_COMMENT}\x7fThis process"
        )
        assert (name, how) == (LIBRARY_2_COMMENT, "comment")

    def test_legacy_comment_phrasing(self):
        r = _MOD.LibraryNameResolver(name_map={})
        com = "AGRIBALYSE v3.2 dataset, 2024.original ecoinvent name: Aluminium scrap, new {RoW}| market for aluminium scrap, new | Cut-off, SThis process is no longer"
        assert r.resolve(
            "Aluminium scrap, new {RoW}| market for | Cut-off, S - Copied from Ecoinvent U", com
        ) == (
            "Aluminium scrap, new {RoW}| market for aluminium scrap, new | Cut-off, S",
            "comment",
        )

    def test_suffix_fallback(self):
        r = _MOD.LibraryNameResolver(name_map={})
        assert r.resolve(COPIED, "no hint here") == (
            "Lime {RoW}| market for lime | Cut-off, S",
            "suffix",
        )

    def test_is_copied(self):
        assert _MOD.is_copied_name(COPIED)
        assert _MOD.is_copied_name(
            "Dolomite {RER}| dolomite production | Cut-off, S - Copied from Ecoinvent"
        )
        assert _MOD.is_copied_name(
            "Nylon 6 {RoW}| market for nylon 6 | Cut-off, S - Copied from Ecoinvent {GLO} U"
        )
        assert not _MOD.is_copied_name("Bread, at plant {FR} U")
        assert not _MOD.is_copied_name(
            "Avocado {GLO}| production | Cut-off, U - Adapted from Ecoinvent U"
        )


class TestDerive:
    def test_copied_block_is_renamed_and_emptied_but_keeps_params_and_comment(
        self, w_ei: Path, tmp_path: Path
    ):
        out = tmp_path / "wo.csv"
        report = _MOD.derive(w_ei, out, name_map=_MOD.NameMap({COPIED: LIBRARY}))
        blocks = {b.identifier(): b for b in _MOD.iter_process_blocks(out)}
        lime = blocks["AGRIBALU000000003100002"]
        assert lime.product_name() == LIBRARY
        assert lime.section("Products").content[0].startswith(f"{LIBRARY};kg;1;100;Compost;")
        for sec in (
            "Resources",
            "Materials/fuels",
            "Emissions to air",
            "Waste to treatment",
            "Avoided products",
        ):
            assert lime.section(sec).raw == ("",), sec
        assert lime.section("Input parameters").content == ("p;1;Undefined;1;0;0;No;kept",)
        assert lime.section("Comment").content[0].startswith("Original name from ecoinvent 3.11")
        assert lime.section("Type").content == ("System",)
        assert report["copied_blocks"] == 2
        assert report["resolved_by"] == {"map": 1, "comment": 1}
        assert report["emptied_by_list"] == 0

    def test_references_to_copied_blocks_are_rewritten_only_in_reference_sections(
        self, w_ei: Path, tmp_path: Path
    ):
        out = tmp_path / "wo.csv"
        _MOD.derive(w_ei, out, name_map=_MOD.NameMap({COPIED: LIBRARY}))
        blocks = {b.identifier(): b for b in _MOD.iter_process_blocks(out)}
        bread = blocks["AGRIBALU000000003100001"]
        assert bread.section("Materials/fuels").content == (
            f"{LIBRARY};kg;0,5;Undefined;0;0;0;",
            "Flour, at plant {FR} U;kg;1;Undefined;0;0;0;",
        )
        # own exchanges and the biosphere stay untouched
        assert bread.section("Emissions to air").content == (
            "Carbon dioxide, fossil;;kg;1;Undefined;0;0;0;",
        )
        assert bread.section("Input parameters").content == (
            "Packaging_Weight;0,03;Undefined;1;0;0;No;ratio",
        )

    def test_second_copied_block_uses_comment_rule(self, w_ei: Path, tmp_path: Path):
        out = tmp_path / "wo.csv"
        _MOD.derive(w_ei, out, name_map=_MOD.NameMap({COPIED: LIBRARY}))
        blocks = {b.identifier(): b for b in _MOD.iter_process_blocks(out)}
        assert blocks["AGRIBALU000000003100003"].product_name() == LIBRARY_2_COMMENT

    def test_non_process_blocks_and_header_pass_through_byte_identical(
        self, w_ei: Path, tmp_path: Path
    ):
        out = tmp_path / "wo.csv"
        _MOD.derive(w_ei, out, name_map=_MOD.NameMap({COPIED: LIBRARY}))
        src, dst = _read_lines(w_ei), _read_lines(out)
        assert dst[: len(HEADER)] == HEADER
        assert dst[-7:] == src[-7:] == ["Units", "", "kg;Mass;1;kg", "", "End", "", ""]
        assert len(dst) < len(src)  # exchanges were dropped

    def test_identity_when_nothing_is_copied(self, tmp_path: Path):
        src = tmp_path / "a.csv"
        _write(
            src,
            HEADER
            + _process("X1", "Bread, at plant {FR} U", refs=["Flour {FR} U;kg;1;Undefined;0;0;0;"]),
        )
        out = tmp_path / "b.csv"
        report = _MOD.derive(src, out, name_map=_MOD.NameMap())
        assert out.read_bytes() == src.read_bytes()
        assert report["copied_blocks"] == 0


class TestNameMap:
    def test_build_name_map_joins_on_identifier(self, w_ei: Path, tmp_path: Path):
        wo = tmp_path / "wo_ref.csv"
        _MOD.derive(w_ei, wo, name_map=_MOD.NameMap({COPIED: LIBRARY}))
        m = _MOD.build_name_map(w_ei, wo)
        assert m.renames == {COPIED: LIBRARY, COPIED_2: LIBRARY_2_COMMENT}
        assert m.emptied == frozenset()

    def test_build_name_map_learns_non_copied_blocks_that_wo_empties(self, tmp_path: Path):
        a = tmp_path / "a.csv"
        b = tmp_path / "b.csv"
        adapted = "Cabbage red {GLO}| production | Cut-off, U - Adapted from Ecoinvent U"
        _write(
            a,
            HEADER
            + _process(
                "I1", adapted, refs=["X {GLO}| market for | Cut-off, U;kg;1;Undefined;0;0;0;"]
            )
            + _process("I2", "Bread {FR} U", refs=["Flour {FR} U;kg;1;Undefined;0;0;0;"]),
        )
        _write(
            b,
            HEADER
            + _process("I1", adapted, air=())
            + _process("I2", "Bread {FR} U", refs=["Flour {FR} U;kg;1;Undefined;0;0;0;"]),
        )
        m = _MOD.build_name_map(a, b)
        assert m.emptied == frozenset({adapted}) and m.renames == {}
        out = tmp_path / "derived.csv"
        rep = _MOD.derive(a, out, name_map=m)
        blocks = {blk.identifier(): blk for blk in _MOD.iter_process_blocks(out)}
        assert blocks["I1"].section("Materials/fuels").raw == ("",)
        assert blocks["I1"].product_name() == adapted
        assert blocks["I2"].section("Materials/fuels").content == (
            "Flour {FR} U;kg;1;Undefined;0;0;0;",
        )
        assert rep["emptied_by_list"] == 1
        assert out.read_bytes() == b.read_bytes()

    def test_build_name_map_rejects_ambiguity(self, tmp_path: Path):
        a = tmp_path / "a.csv"
        b = tmp_path / "b.csv"
        _write(a, HEADER + _process("I1", COPIED) + _process("I2", COPIED))
        _write(
            b,
            HEADER
            + _process("I1", LIBRARY)
            + _process("I2", "Other {RoW}| market for other | Cut-off, U"),
        )
        with pytest.raises(ValueError, match="ambiguous"):
            _MOD.build_name_map(a, b)

    def test_name_map_json_round_trip(self, tmp_path: Path):
        path = tmp_path / "map.json"
        _MOD.save_name_map(_MOD.NameMap({COPIED: LIBRARY}, frozenset({"Z {GLO} U"})), path)
        assert _MOD.load_name_map(path) == _MOD.NameMap({COPIED: LIBRARY}, frozenset({"Z {GLO} U"}))
        assert json.loads(path.read_text(encoding="utf-8"))["entries"] == {COPIED: LIBRARY}


class TestCompare:
    def test_compare_reports_identical_and_differing_sections(self, w_ei: Path, tmp_path: Path):
        wo = tmp_path / "wo.csv"
        _MOD.derive(w_ei, wo, name_map=_MOD.NameMap({COPIED: LIBRARY}))
        same = _MOD.compare_exports(wo, wo)
        assert (
            same["identical"] == 3
            and same["differing"] == {}
            and same["only_a"] == []
            and same["only_b"] == []
        )
        diff = _MOD.compare_exports(w_ei, wo)
        assert diff["identical"] == 0
        assert diff["differing"][("Materials/fuels",)] == 1  # bread: reference rewritten
        assert set(diff["differing"]) >= {
            ("Materials/fuels",),
            ("Emissions to air", "Materials/fuels", "Products", "Resources"),
        }

    def test_compare_ignores_volatile_sections(self, tmp_path: Path):
        a = tmp_path / "a.csv"
        b = tmp_path / "b.csv"
        _write(a, HEADER + _process("I1", "Bread {FR} U"))
        lines = _process("I1", "Bread {FR} U")
        lines[lines.index("Status") + 1 : lines.index("Status") + 1] = []  # no-op, keep structure
        _write(b, HEADER + lines[:-2] + ["Date", "01/01/2026", "", "End", ""])
        rep = _MOD.compare_exports(a, b)
        assert rep["identical"] == 1


class TestMultiOutputAndIdempotence:
    def test_multi_output_copied_block_renames_every_product_and_its_references(
        self, tmp_path: Path
    ):
        co = "Heat, district {RoW}| market for | Cut-off, S - Copied from Ecoinvent U"
        co_lib = "Heat, district or industrial {RoW}| market for heat | Cut-off, S"
        src = tmp_path / "a.csv"
        _write(
            src,
            HEADER
            + _process(
                "I1",
                COPIED,
                products=[f"{co};MJ;1;50;Heat;Others\\Copied from Ecoinvent;"],
            )
            + _process(
                "I2",
                "Bread {FR} U",
                refs=[f"{co};MJ;2;Undefined;0;0;0;", f"{COPIED};kg;1;Undefined;0;0;0;"],
            ),
        )
        out = tmp_path / "b.csv"
        report = _MOD.derive(src, out, name_map=_MOD.NameMap({COPIED: LIBRARY, co: co_lib}))
        blocks = {b.identifier(): b for b in _MOD.iter_process_blocks(out)}
        assert blocks["I1"].section("Products").content == (
            f"{LIBRARY};kg;1;100;Compost;Others\\Copied from Ecoinvent;",
            f"{co_lib};MJ;1;50;Heat;Others\\Copied from Ecoinvent;",
        )
        assert blocks["I2"].section("Materials/fuels").content == (
            f"{co_lib};MJ;2;Undefined;0;0;0;",
            f"{LIBRARY};kg;1;Undefined;0;0;0;",
        )
        assert report["copied_blocks"] == 2
        assert report["resolved_by"] == {"map": 2}

    def test_emptied_block_whose_sections_are_already_empty_is_left_untouched(self, tmp_path: Path):
        adapted = "Cabbage red {GLO}| production | Cut-off, U - Adapted from Ecoinvent U"
        src = tmp_path / "a.csv"
        _write(src, HEADER + _process("I1", adapted, air=()))
        out = tmp_path / "b.csv"
        report = _MOD.derive(src, out, name_map=_MOD.NameMap(emptied=frozenset({adapted})))
        assert out.read_bytes() == src.read_bytes()
        assert report["emptied_by_list"] == 1
        assert report["blocks_changed"] == 0


class TestCli:
    def test_derive_with_an_explicit_missing_name_map_fails(self, w_ei: Path, tmp_path: Path):
        with pytest.raises(SystemExit) as exc:
            _MOD.main(
                [
                    "derive",
                    "--w-ei",
                    str(w_ei),
                    "--out",
                    str(tmp_path / "wo.csv"),
                    "--name-map",
                    str(tmp_path / "missing.json"),
                ]
            )
        assert exc.value.code != 0

    def test_derive_without_the_default_name_map_warns_on_stderr(
        self, w_ei: Path, tmp_path: Path, capsys, monkeypatch
    ):
        monkeypatch.setattr(_MOD, "_default_name_map_path", lambda paths: tmp_path / "absent.json")
        out = tmp_path / "wo.csv"
        assert _MOD.main(["derive", "--w-ei", str(w_ei), "--out", str(out)]) == 0
        captured = capsys.readouterr()
        assert "absent.json" in captured.err
        assert "WARNING" in captured.err
        assert json.loads(captured.out)["name_map"] is None
        assert out.exists()
