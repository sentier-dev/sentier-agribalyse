from __future__ import annotations

import dataclasses
import json

import numpy as np
import pandas as pd
import pytest
from scipy import sparse as sp

from bafu_background import (
    BackgroundSwap,
    BafuComparison,
    ComparisonReport,
    DashboardData,
    EfCategory,
    LinearSolver,
    LineResolver,
    MappingLine,
    ResolvedLine,
    TargetKind,
    UnitFactor,
)

FULL = np.array([2.0, 2.0, 7.0, 15.0, 5.0])  # scores of the toy system, by hand


def _line(kind=TargetKind.BAFU, name="Steel, at plant", location="RER", **over) -> MappingLine:
    fields = {
        "source_file": "non_agri",
        "line": 3,
        "replaced_name": "Steel {GLO}| market for | Cut-off, S - Copied from Ecoinvent U",
        "replaced_code": None,
        "target_kind": kind,
        "target_name": name,
        "target_location": location,
        "factor_unit": None,
        "replaced_per_target": None,
        "tech_grade": "3",
        "geo_grade": "2",
        "comment": None,
    }
    return MappingLine(**{**fields, **over})


def _resolved(position, kind, *, amount=1.0, bafu=None, target=None) -> ResolvedLine:
    return ResolvedLine(
        line=_line(kind),
        status=ResolvedLine.OK,
        replaced_position=position,
        target_position=target,
        target_bafu_code=bafu,
        target_per_replaced=amount,
    )


def test_adjoint_scores_match_hand_values(toy_system, co2):
    assert toy_system.scores(co2)[:, 0] == pytest.approx(FULL)
    assert toy_system.foreground.tolist() == [2, 3, 4]
    assert toy_system.background.tolist() == [0, 1]
    assert toy_system.total_output(np.array([0, 0, 0, 1.0, 0])) == pytest.approx([5, 2, 1, 1, 0])


def test_reference_reproduces_full_system(toy_system, co2):
    direct, full = toy_system.direct_impacts(co2), toy_system.scores(co2)
    reference = BackgroundSwap(toy_system).reference(direct, full)
    assert reference[:, 0] == pytest.approx(FULL[2:])


def test_bafu_target_shifts_by_demand_times_difference(toy_system, co2):
    direct, full = toy_system.direct_impacts(co2), toy_system.scores(co2)
    lines = [_resolved(1, TargetKind.BAFU, amount=2.0, bafu="b1")]
    result = BackgroundSwap(toy_system).swapped(direct, full, lines, {"b1": np.array([10.0])})
    # a1 takes 2 e2: 3 + 2 x (2 x 10); a2 = a1 + 4 e1 (uncovered, ecoinvent score 2)
    assert result.scores[:, 0] == pytest.approx([43.0, 51.0, 5.0])
    assert result.scores_without_unmapped[:, 0] == pytest.approx([43.0, 43.0, 5.0])
    unmapped = result.unmapped_inputs
    assert unmapped["position"].tolist() == [0]
    assert unmapped["usage"].tolist() == pytest.approx([4.0])


def test_dummy_removes_the_contribution(toy_system, co2):
    direct, full = toy_system.direct_impacts(co2), toy_system.scores(co2)
    lines = [_resolved(1, TargetKind.DUMMY, amount=0.0), _resolved(0, TargetKind.DUMMY, amount=0.0)]
    result = BackgroundSwap(toy_system).swapped(direct, full, lines, {})
    assert result.scores[:, 0] == pytest.approx([3.0, 3.0, 5.0])
    assert result.unmapped_inputs.empty


def test_agribalyse_target_moves_the_input_into_the_block(toy_system, co2):
    direct, full = toy_system.direct_impacts(co2), toy_system.scores(co2)
    # e1 is replaced by 0.5 a3 (score 5): a2 = a1 + 4 x 0.5 x 5
    lines = [_resolved(0, TargetKind.AGRIBALYSE, amount=0.5, target=4)]
    result = BackgroundSwap(toy_system).swapped(direct, full, lines, {})
    assert result.scores[:, 0] == pytest.approx([7.0, 17.0, 5.0])


def test_replaced_agribalyse_dataset_is_treated_like_an_outside_row(toy_system, co2):
    direct, full = toy_system.direct_impacts(co2), toy_system.scores(co2)
    # a1 itself is replaced by a BAFU process of score 1: a2 = 1 + 4 x 2
    lines = [_resolved(2, TargetKind.BAFU, amount=1.0, bafu="b")]
    result = BackgroundSwap(toy_system).swapped(direct, full, lines, {"b": np.array([1.0])})
    assert result.scores[:, 0] == pytest.approx([7.0, 9.0, 5.0])


def test_self_target_is_left_alone(toy_system, co2):
    direct, full = toy_system.direct_impacts(co2), toy_system.scores(co2)
    lines = [_resolved(0, TargetKind.AGRIBALYSE, amount=1.0, target=3)]  # a2 takes e1
    result = BackgroundSwap(toy_system).swapped(direct, full, lines, {})
    assert result.n_self_targets == 1
    assert result.scores[:, 0] == pytest.approx(FULL[2:])


def test_solver_rejects_a_singular_system():
    singular = sp.csc_matrix(np.array([[1.0, 1.0], [1.0, 1.0]]))
    with pytest.raises(RuntimeError):
        LinearSolver().solve(singular, np.array([1.0, 2.0]))


@pytest.fixture
def resolver(toy_system) -> LineResolver:
    bafu = pd.DataFrame(
        {
            "code": ["b1", "b2"],
            "name": ["Steel, at plant", "Electricity, at grid"],
            "location": ["RER", "CH"],
            "unit": ["kilogram", "megajoule"],
        }
    )
    targets = pd.DataFrame(
        {
            "source_name": ["Steel {GLO}| market for | Cut-off, S"],
            "target_name": ["market for steel"],
            "target_reference_product": ["steel"],
            "target_location": ["GLO"],
        }
    )
    by_form = {"Steel {RER}| steel production | Cut-off, S": ("ecoinvent-3.11-cutoff", "e1")}
    return LineResolver(
        activities=toy_system.activities,
        bafu_processes=bafu,
        foreground_database="agribalyse-4.0",
        ademe_targets=targets,
        simapro_resolver=by_form.get,
        unit_factor=UnitFactor(),
    )


def test_resolver_routes(resolver):
    lines = [
        _line(),  # ADEME's table -> e2, BAFU by name + location
        _line(replaced_name="Steel {RER}| steel production | Cut-off, S"),  # naming rule -> e1
        _line(replaced_name="Wheat, at farm {FR} U", kind=TargetKind.DUMMY, name=None),
        _line(
            replaced_name="x",
            replaced_code="agribalyse-4.0::a2",
            kind=TargetKind.AGRIBALYSE,
            name="Salt {FR} U",
            location=None,
        ),
        _line(replaced_name="Nothing {GLO}| nothing | Cut-off, S"),
        _line(replaced_name="Steel {GLO}| market for | Cut-off, S - Adapted from Ecoinvent U"),
        _line(replaced_name="Bread", location="CH"),  # process name; BAFU name at wrong location
    ]
    out = resolver.resolve(lines)
    assert [o.status for o in out] == [
        "ok",
        "ok",
        "ok",
        "ok",
        "replaced_unresolved",
        "duplicate_of_earlier_line",
        "target_unresolved",
    ]
    assert (out[0].replaced_position, out[0].target_bafu_code, out[0].target_per_replaced) == (
        1,
        "b1",
        1.0,
    )
    assert out[1].replaced_position == 0
    assert (out[2].replaced_position, out[2].target_per_replaced) == (2, 0.0)
    assert (out[3].replaced_position, out[3].target_position) == (3, 4)


def test_product_name_wins_over_a_process_name_shared_by_two_products(resolver):
    """One AGRIBALYSE process can carry two products ("Soybean oil, at plant {FR}"
    yields soybean oil and grapeseed oil): the product name settles it."""
    activities = resolver.activities.copy()
    activities.loc[3, ["name", "reference_product"]] = ["Oil, at plant {FR}", "Soy oil {FR} U"]
    activities.loc[4, ["name", "reference_product"]] = [
        "Oil, at plant {FR}",
        "Oil, at plant {FR} U",
    ]
    shared = dataclasses.replace(resolver, activities=activities)
    out = shared.resolve(
        [
            _line(
                replaced_name="Wheat, at farm {FR} U",
                kind=TargetKind.AGRIBALYSE,
                name="Oil, at plant {FR} U",
                location=None,
            ),
            _line(replaced_name="Oil, at plant {FR} U", kind=TargetKind.DUMMY, name=None),
        ]
    )
    assert [o.status for o in out] == ["ok", "ok"]
    assert (out[0].target_position, out[1].replaced_position) == (4, 4)


def test_second_line_on_the_same_dataset_with_another_replacement_is_flagged(resolver):
    same = _line(replaced_name="Steel {GLO}| market for | Cut-off, S - Adapted from Ecoinvent U")
    other = _line(
        replaced_name="Steel {GLO}| market for | Cut-off, S - Copied from Ecoinvent U",
        kind=TargetKind.DUMMY,
        name=None,
    )
    out = resolver.resolve([_line(), same, other])
    assert [o.status for o in out] == [
        "ok",
        "duplicate_of_earlier_line",
        "other_replacement_than_earlier_line",
    ]
    assert [o.earlier_line for o in out] == [None, out[0].line.line, out[0].line.line]
    assert not out[2].usable


def test_forced_link_settles_a_name_with_two_entries(resolver):
    targets = pd.DataFrame(
        {
            "source_name": ["Steel {GLO}| market for | Cut-off, S"] * 2,
            "target_name": ["market for steel", "steel production"],
            "target_reference_product": ["steel", "steel"],
            "target_location": ["GLO", "RER"],
            "forced": [False, True],
        }
    )
    out = dataclasses.replace(resolver, ademe_targets=targets).resolve([_line()])
    assert (out[0].status, out[0].replaced_position) == ("ok", 0)
    unforced = dataclasses.replace(resolver, ademe_targets=targets.assign(forced=False))
    assert unforced.resolve([_line()])[0].status == "replaced_ambiguous"


def test_resolver_amounts(resolver):
    with_factor = _line(replaced_per_target=2.86, factor_unit="kg")
    other_quantity = _line(name="Electricity, at grid", location="CH")
    energy = _line(
        name="Electricity, at grid", location="CH", replaced_per_target=0.5, factor_unit="kWh"
    )
    out = resolver.resolve([with_factor])
    assert out[0].target_per_replaced == pytest.approx(1 / 2.86)
    assert resolver.resolve([other_quantity])[0].status == "unit_unexplained"
    # 0.5 kg per kWh of target, target counted in MJ in our data: 2 kWh = 7.2 MJ per kg
    assert resolver.resolve([energy])[0].target_per_replaced == pytest.approx(7.2)


def test_comparison_and_report(toy_system, co2, resolver, tmp_path):
    bafu_scores = pd.DataFrame(
        {
            "code": ["b1", "b2"],
            "name": ["Steel, at plant", "Electricity, at grid"],
            "location": ["RER", "CH"],
            "unit": ["kilogram", "megajoule"],
            "climate": [10.0, 1.0],
        }
    )
    categories = (EfCategory("climate", "ef-3.1:climate-change", "Climate Change"),)
    lines = resolver.resolve(
        [
            _line(replaced_per_target=0.5, factor_unit="kg"),
            _line(replaced_name="Nothing {GLO}| nothing | Cut-off, S"),
        ]
    )
    comparison = BafuComparison(
        system=toy_system, categories=categories, factors=co2, bafu_scores=bafu_scores
    )
    result = comparison.run(lines, np.array([2, 3, 4]))
    products = result.products
    assert products["climate_ecoinvent"].tolist() == pytest.approx([7.0, 15.0, 5.0])
    assert products["climate_bafu"].tolist() == pytest.approx([43.0, 51.0, 5.0])
    assert products["climate_pct"].tolist() == pytest.approx([36 / 7 * 100, 240.0, 0.0])
    assert products["climate_bafu_still_from_ecoinvent_pct"].tolist() == pytest.approx(
        [0.0, 8 / 51 * 100, 0.0]
    )
    pair = result.pairs.iloc[0]
    assert pair["climate_ratio"] == pytest.approx(10.0)  # 2 x 10 against 2
    assert pair["usage"] == pytest.approx(4.0)  # a1 and a2 each need 2 e2
    assert result.checks["block_method_max_gap"] < 1e-12
    assert result.unmapped_inputs["name"].tolist() == ["steel production"]
    top = result.drivers[result.drivers["dataset"] == "Bread"].iloc[0]
    assert (top["replaced"], top["contribution"]) == ("market for steel", pytest.approx(36.0))

    report = ComparisonReport(result=result, categories=categories, context={"run": "test"})
    path = report.write(tmp_path / "out", lines)
    sheets = pd.read_excel(path, sheet_name=None)
    assert list(sheets) == [
        "README",
        "products",
        "product_summary",
        "climate_drivers",
        "pairs",
        "pair_summary",
        "lines_not_applied",
        "unmapped_ecoinvent_inputs",
    ]
    assert len(sheets["lines_not_applied"]) == 1
    assert not any("ecoinvent" in c for c in sheets["pairs"].columns)
    assert (tmp_path / "out" / "run_report.json").exists()
    summary = report.product_summary().iloc[0]
    assert (summary["n"], summary["median_pct"]) == (3, pytest.approx(240.0))

    result.products.insert(
        5, "simapro_category", ["Agricultural\\Food\\Bakery\\Bread", "Metals\\Market", None]
    )
    data_path = DashboardData(report=report).write(tmp_path / "out")
    data = json.loads(data_path.read_text())
    assert data_path.name == "dashboard.json"
    assert data["categories"] == [{"short": "climate", "label": "Climate Change"}]
    assert data["groups"] == ["", "Food / Bakery", "Metals / Market"]
    first = data["products"][0]
    assert (first[4], first[6], first[7]) == (1, [7.0], [43.0])
    assert first[8] == [pytest.approx(36 / 7 * 100, rel=1e-3)]
    assert data["boxes"]["all"][0]["n"] == 3
    assert data["boxes"]["by_group"]["Metals / Market"][0]["median"] == pytest.approx(240.0)
    assert len(data["lines_not_applied"]) == 1
    assert set(data) == {"meta", "categories", "groups", "products", "boxes", "lines_not_applied"}
    assert data["meta"]["line_status"]["ok"] == 1
