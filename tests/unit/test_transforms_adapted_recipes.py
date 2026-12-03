"""``AdaptedRecipes`` — ADEME's changes, their JSON form and their SimaPro rendering."""

from __future__ import annotations

import json

from transforms import (
    ActivityIdentity,
    AdaptedBlockRenderer,
    AdaptedRecipe,
    AdaptedRecipes,
    NotRebuilt,
    Repoint,
    SimaproBlockReader,
    SourceRow,
    Substitute,
)

NAME = "Soybean {BR-GO}| soybean production | Cut-off, U - Adapted from Ecoinvent U"
SOURCE = ActivityIdentity(name="soybean production", reference_product="soybean", location="BR-GO")
POWER = ActivityIdentity(
    name="market for electricity, medium voltage",
    reference_product="electricity, medium voltage",
    location="BR",
)
POWER_FR = "Electricity, medium voltage {FR}| market for | Cut-off, S - Copied from Ecoinvent U"

RECIPE = AdaptedRecipe(
    name=NAME,
    identifier="AGB0001",
    category_type="material",
    section="Products",
    product=(NAME, "kg", "1", "100", "not defined", "Others\\Adapted"),
    source=SOURCE,
    scale=2.0,
    remove=(SourceRow(flow="chlorpyrifos-soil"), SourceRow(activity=POWER, occurrence=1)),
    repoint=(
        Repoint(
            row=SourceRow(activity=POWER),
            section="Electricity/heat",
            to=POWER_FR,
            unit="MJ",
            multiplier=3.6,
        ),
    ),
    lines=(("Emissions to soil", (("Chlorpyrifos", "agricultural", "kg", "3,0E-5"),)),),
)
MIX = AdaptedRecipe(
    name="Soybean, cut-off date 2008 {BR}| market | Cut-off, U - Adapted from Ecoinvent",
    identifier="AGB0002",
    category_type="material",
    section="Products",
    product=("Soybean, cut-off date 2008 {BR}| market", "kg", "1", "100", "not defined", "Cat"),
    source=None,
    lines=(("Materials/fuels", ((NAME, "kg", "3/20"),)),),
)


class TestJson:
    def test_round_trip(self, tmp_path):
        recipes = AdaptedRecipes(
            recipes=(RECIPE, MIX),
            not_rebuilt=(NotRebuilt("Blow moulding {FR}", "AGB0003", "aggregated inventory"),),
            source_database="ecoinvent-3.9.1-cutoff",
        )
        path = tmp_path / "recipes.json"

        recipes.dump(path)
        loaded = AdaptedRecipes.load(path)

        assert loaded.recipes == recipes.recipes
        assert loaded.not_rebuilt == recipes.not_rebuilt
        assert loaded.source_database == "ecoinvent-3.9.1-cutoff"

    def test_substitutes_and_note_round_trip(self, tmp_path):
        recipe = AdaptedRecipe(
            **{
                **RECIPE.__dict__,
                "substitute": (
                    Substitute(row=SourceRow(activity=POWER), activity=SOURCE),
                    Substitute(row=SourceRow(activity=POWER, occurrence=1), amount=1.0),
                ),
                "note": "ADEME: electricity, medium voltage {FR}",
            }
        )
        path = tmp_path / "recipes.json"

        AdaptedRecipes(recipes=(recipe,)).dump(path)

        assert AdaptedRecipes.load(path).recipes == (recipe,)
        written = json.loads(path.read_text())["processes"][0]["substitute"]
        assert "amount" not in written[0] and written[1]["amount"] == 1.0

    def test_a_missing_file_is_an_empty_set(self, tmp_path):
        assert AdaptedRecipes.load(tmp_path / "absent.json").recipes == ()

    def test_a_repoint_is_written_without_an_amount(self, tmp_path):
        path = tmp_path / "recipes.json"

        AdaptedRecipes(recipes=(RECIPE,)).dump(path)

        repoint = json.loads(path.read_text())["processes"][0]["repoint"][0]
        assert repoint == {
            "input": POWER.to_json(),
            "section": "Electricity/heat",
            "to": POWER_FR,
            "unit": "MJ",
            "multiplier": 3.6,
        }

    def test_a_mix_has_no_source(self, tmp_path):
        path = tmp_path / "recipes.json"

        AdaptedRecipes(recipes=(MIX,)).dump(path)

        assert json.loads(path.read_text())["processes"][0]["source"] is None

    def test_counts_and_reference_amount(self):
        assert RECIPE.amount == 1.0
        assert RECIPE.n_explicit_amounts == 1


class TestRender:
    def _block(self, recipe: AdaptedRecipe = RECIPE):
        raw = AdaptedBlockRenderer().render(AdaptedRecipes(recipes=(recipe,)))
        return next(SimaproBlockReader().blocks(raw))

    def test_block_carries_the_product_line_and_identifier(self):
        block = self._block()

        assert block.product_name == NAME
        assert block.identifier == "AGB0001"
        assert block.process_type == "Unit process"
        assert block.category_type == "material"

    def test_ademe_lines_are_rendered_with_their_amount(self):
        assert self._block().lines("Emissions to soil") == (
            "Chlorpyrifos;agricultural;kg;3,0E-5;Undefined;0;0;0;",
        )

    def test_a_repoint_is_a_tagged_placeholder_line(self):
        assert self._block().lines("Electricity/heat") == (
            f"{POWER_FR};MJ;1;Undefined;0;0;0;adapted-recipe-repoint:0",
        )

    def test_a_copied_elementary_flow_is_a_placeholder_in_flow_form(self):
        copy = Repoint(
            row=SourceRow(flow="co2-air"),
            section="Emissions to air",
            to="Carbon dioxide, biogenic",
            unit="kg",
            subcompartment="high. pop.",
            copy=True,
        )
        recipe = AdaptedRecipe(**{**RECIPE.__dict__, "repoint": (copy,)})

        assert self._block(recipe).lines("Emissions to air") == (
            "Carbon dioxide, biogenic;high. pop.;kg;1;Undefined;0;0;0;adapted-recipe-repoint:0",
        )
        assert AdaptedRecipe.from_json(recipe.to_json()) == recipe

    def test_placeholder_offsets_count_lines_from_the_product_line(self):
        renderer = AdaptedBlockRenderer()
        lines = renderer.render(AdaptedRecipes(recipes=(RECIPE,))).decode("latin-1").split("\r\n")
        product = next(i for i, line in enumerate(lines) if line.startswith(NAME + ";kg"))

        offsets = renderer.placeholder_offsets(RECIPE)

        assert list(offsets) == [0]
        assert lines[product + offsets[0]].endswith("adapted-recipe-repoint:0")

    def test_removed_exchanges_leave_no_trace_in_the_block(self):
        raw = AdaptedBlockRenderer().render(AdaptedRecipes(recipes=(RECIPE,)))

        assert b"chlorpyrifos-soil" not in raw

    def test_one_block_per_recipe_in_latin_1_with_crlf(self):
        raw = AdaptedBlockRenderer().render(AdaptedRecipes(recipes=(RECIPE, MIX)))

        assert len(list(SimaproBlockReader().blocks(raw))) == 2
        assert raw.count(b"\r\n") == raw.count(b"\n")

    def test_a_mix_keeps_its_formula_amounts(self):
        assert self._block(MIX).lines("Materials/fuels") == (f"{NAME};kg;3/20;Undefined;0;0;0;",)
