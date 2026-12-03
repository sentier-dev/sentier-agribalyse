"""``AdaptedRebuilder`` — adapted datasets completed from the user's snapshot."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from matching.ecoinvent_catalog import EcoinventActivityRef, EcoinventCatalog
from tests.fixtures.builders import FakeSimaProImporter
from transforms import (
    ActivityIdentity,
    AdaptedBlockRenderer,
    AdaptedRebuilder,
    AdaptedRecipe,
    AdaptedRecipeError,
    AdaptedRecipes,
    Repoint,
    SourceRow,
    Substitute,
)

EI = "ecoinvent-3.9.1-cutoff"
BIO = "ecoinvent-3.9.1-biosphere"
AGB = "agribalyse-3.2"

SOY = "Soybean {BR-GO}| soybean production | Cut-off, U - Adapted from Ecoinvent U"
POWER_FR = "Electricity, medium voltage {FR}| market for | Cut-off, S - Copied from Ecoinvent U"
POWER = "electricity, medium voltage"


def _ref(code, name, location, product, unit="kilogram") -> EcoinventActivityRef:
    return EcoinventActivityRef(
        db=EI, code=code, name=name, unit=unit, location=location, reference_product=product
    )


CATALOG = EcoinventCatalog(
    db_names=(EI,),
    activities=(
        _ref("soy-go", "soybean production", "BR-GO", "soybean"),
        _ref("urea", "market for urea", "GLO", "urea"),
        _ref("seed", "market for soybean seed", "GLO", "soybean seed"),
        _ref("lorry", "market for transport, lorry", "GLO", "transport, lorry", "ton kilometer"),
        _ref("power-br", f"market for {POWER}", "BR", POWER, "kilowatt hour"),
    ),
)
SOURCE = ActivityIdentity("soybean production", "soybean", "BR-GO")
LORRY = ActivityIdentity("market for transport, lorry", "transport, lorry", "GLO")
POWER_BR = ActivityIdentity(f"market for {POWER}", POWER, "BR")


def _exchanges() -> pd.DataFrame:
    rows = [
        ("soy-go", EI, "soy-go", 2.0, "production"),
        ("soy-go", EI, "urea", 0.04, "technosphere"),
        ("soy-go", EI, "seed", 0.1, "technosphere"),
        ("soy-go", EI, "lorry", 0.2, "technosphere"),
        ("soy-go", EI, "lorry", 0.6, "technosphere"),
        ("soy-go", EI, "power-br", 1.0, "technosphere"),
        ("soy-go", BIO, "co2-air", 0.6, "biosphere"),
        ("soy-go", BIO, "chlor-soil", 0.0404, "biosphere"),
    ]
    return pd.DataFrame(
        [
            {
                "output_database": EI,
                "output_code": out,
                "input_database": db,
                "input_code": code,
                "amount": amount,
                "type": kind,
            }
            for out, db, code, amount, kind in rows
        ]
    )


def _recipe(**overrides) -> AdaptedRecipe:
    fields = {
        "name": SOY,
        "identifier": "AGB0001",
        "category_type": "material",
        "section": "Products",
        "product": (SOY, "kg", "1", "100", "not defined", "Cat"),
        "source": SOURCE,
        "remove": (SourceRow(flow="chlor-soil"), SourceRow(activity=LORRY, occurrence=1)),
        "repoint": (
            Repoint(
                row=SourceRow(activity=POWER_BR),
                section="Electricity/heat",
                to=POWER_FR,
                unit="kWh",
            ),
        ),
        "lines": (("Emissions to soil", (("Chlorpyrifos", "agricultural", "kg", "3,0E-5"),)),),
    }
    return AdaptedRecipe(**{**fields, **overrides})


PRODUCT_LINE = 100


def _parsed(placeholder_amount: float = 1.0, recipe: AdaptedRecipe | None = None) -> list[dict]:
    """The recipe's block as the importer leaves it: the product line,
    ADEME's line, and one placeholder per repoint, each with the line
    number it has in the rendered block."""
    recipe = recipe or _recipe()
    offsets = AdaptedBlockRenderer().placeholder_offsets(recipe)
    placeholders = [
        {
            "type": "technosphere",
            "name": repoint.to,
            "unit": repoint.unit,
            "amount": placeholder_amount,
            "loc": placeholder_amount,
            "line_no": PRODUCT_LINE + offsets[index],
        }
        for index, repoint in enumerate(recipe.repoint)
    ]
    return [
        {
            "database": AGB,
            "code": "AGB0001",
            "type": "process",
            "name": SOY,
            "exchanges": [
                {
                    "type": "production",
                    "name": SOY,
                    "amount": 1.0,
                    "input": (AGB, "soy-product"),
                    "line_no": PRODUCT_LINE,
                },
                {"type": "biosphere", "name": "Chlorpyrifos", "amount": 3e-5, "line_no": 1},
                *placeholders,
            ],
        },
        {"database": AGB, "code": "soy-product", "type": "product", "name": SOY},
    ]


@pytest.fixture
def rebuilder(settings) -> AdaptedRebuilder:
    paths = settings.paths
    _exchanges().to_parquet(paths.ecoinvent_exchanges_parquet)
    paths.edge_label_corrections_json.write_text(json.dumps({"replace": []}))
    AdaptedRecipes(recipes=(_recipe(),)).dump(paths.adapted_processes_json)
    return AdaptedRebuilder(settings=settings, catalog=CATALOG)


def _soy(sp) -> dict:
    return next(ds for ds in sp.data if ds["code"] == "AGB0001")


def _inputs(ds: dict, kind: str) -> dict[tuple[str, str], float]:
    return {
        tuple(e["input"]): e["amount"]
        for e in ds["exchanges"]
        if e["type"] == kind and "input" in e
    }


class TestComplete:
    def test_unchanged_exchanges_come_from_the_snapshot_per_unit_of_product(self, rebuilder):
        sp = FakeSimaProImporter(data=_parsed())

        rebuilder.apply(sp)

        soy = _soy(sp)
        assert _inputs(soy, "technosphere") == {
            (EI, "urea"): pytest.approx(0.02),
            (EI, "seed"): pytest.approx(0.05),
            (EI, "lorry"): pytest.approx(0.1),
        }
        assert _inputs(soy, "biosphere") == {(BIO, "co2-air"): pytest.approx(0.3)}

    def test_removed_exchanges_are_not_taken(self, rebuilder):
        sp = FakeSimaProImporter(data=_parsed())

        stats = rebuilder.apply(sp)

        assert (BIO, "chlor-soil") not in _inputs(_soy(sp), "biosphere")
        assert stats["removed"] == 2

    def test_occurrence_picks_one_of_several_exchanges_with_the_same_input(self, rebuilder):
        """Two lorry exchanges; the recipe removes the larger one (occurrence 1)."""
        sp = FakeSimaProImporter(data=_parsed())

        rebuilder.apply(sp)

        assert _inputs(_soy(sp), "technosphere")[(EI, "lorry")] == pytest.approx(0.1)

    def test_a_repoint_gives_its_amount_to_the_placeholder_line(self, rebuilder):
        sp = FakeSimaProImporter(data=_parsed())

        rebuilder.apply(sp)

        (line,) = [e for e in _soy(sp)["exchanges"] if e.get("name") == POWER_FR]
        assert line["amount"] == pytest.approx(0.5)
        assert (EI, "power-br") not in _inputs(_soy(sp), "technosphere")

    def test_what_the_pipeline_did_to_the_placeholder_is_kept(self, rebuilder):
        """A unit normalisation that turned the placeholder 1 into 3.6 is a
        factor on the amount."""
        sp = FakeSimaProImporter(data=_parsed(placeholder_amount=3.6))

        rebuilder.apply(sp)

        (line,) = [e for e in _soy(sp)["exchanges"] if e.get("name") == POWER_FR]
        assert line["amount"] == pytest.approx(1.8)

    def test_ademe_lines_stay_as_parsed(self, rebuilder):
        sp = FakeSimaProImporter(data=_parsed())

        rebuilder.apply(sp)

        ademe = {"type": "biosphere", "name": "Chlorpyrifos", "amount": 3e-5, "line_no": 1}
        assert ademe in _soy(sp)["exchanges"]

    def test_scale_and_unit_multiplier_apply(self, settings, rebuilder):
        repoint = Repoint(
            row=SourceRow(activity=POWER_BR),
            section="Electricity/heat",
            to=POWER_FR,
            unit="MJ",
            multiplier=3.6,
        )
        recipe = _recipe(scale=2.0, repoint=(repoint,))
        AdaptedRecipes(recipes=(recipe,)).dump(settings.paths.adapted_processes_json)
        sp = FakeSimaProImporter(data=_parsed(recipe=recipe))

        rebuilder.apply(sp)

        soy = _soy(sp)
        assert _inputs(soy, "technosphere")[(EI, "urea")] == pytest.approx(0.04)
        (line,) = [e for e in soy["exchanges"] if e.get("name") == POWER_FR]
        assert line["amount"] == pytest.approx(3.6)

    def test_a_copy_gets_the_amount_and_leaves_the_source_exchange(self, settings, rebuilder):
        copy = Repoint(
            row=SourceRow(activity=ActivityIdentity("market for urea", "urea", "GLO")),
            section="Waste to treatment",
            to=POWER_FR,
            unit="kg",
            copy=True,
        )
        recipe = _recipe(repoint=(copy,))
        AdaptedRecipes(recipes=(recipe,)).dump(settings.paths.adapted_processes_json)
        sp = FakeSimaProImporter(data=_parsed(recipe=recipe))

        stats = rebuilder.apply(sp)

        soy = _soy(sp)
        (line,) = [e for e in soy["exchanges"] if e.get("name") == POWER_FR]
        assert line["amount"] == pytest.approx(0.02)
        assert _inputs(soy, "technosphere")[(EI, "urea")] == pytest.approx(0.02)
        assert stats["copied"] == 1 and stats["repointed"] == 0

    def test_a_substitute_draws_the_exchange_from_another_activity(self, settings, rebuilder):
        """ecoinvent's amount, another provider named the way ecoinvent names it."""
        seed = ActivityIdentity("market for soybean seed", "soybean seed", "GLO")
        urea = ActivityIdentity("market for urea", "urea", "GLO")
        recipe = _recipe(
            repoint=(), substitute=(Substitute(row=SourceRow(activity=urea), activity=seed),)
        )
        AdaptedRecipes(recipes=(recipe,)).dump(settings.paths.adapted_processes_json)
        sp = FakeSimaProImporter(data=_parsed(recipe=recipe))

        stats = rebuilder.apply(sp)

        # urea's 0.02 now comes from the seed market, on top of the seed's own 0.05
        amounts = sorted(
            e["amount"] for e in _soy(sp)["exchanges"] if tuple(e.get("input", ())) == (EI, "seed")
        )
        assert amounts == [pytest.approx(0.02), pytest.approx(0.05)]
        assert (EI, "urea") not in _inputs(_soy(sp), "technosphere")
        assert stats["substituted"] == 1

    def test_a_substitute_can_carry_ademes_amount(self, settings, rebuilder):
        urea = ActivityIdentity("market for urea", "urea", "GLO")
        recipe = _recipe(
            repoint=(), substitute=(Substitute(row=SourceRow(activity=urea), amount=0.5),)
        )
        AdaptedRecipes(recipes=(recipe,)).dump(settings.paths.adapted_processes_json)
        sp = FakeSimaProImporter(data=_parsed(recipe=recipe))

        rebuilder.apply(sp)

        assert _inputs(_soy(sp), "technosphere")[(EI, "urea")] == pytest.approx(0.5)

    def test_an_input_that_is_a_rebuilt_unit_copy_goes_to_its_twin(self, rebuilder):
        sp = FakeSimaProImporter(data=_parsed())
        twin = (AGB, "ecoinvent-unit-copy-product-urea")

        stats = rebuilder.apply(sp, {(EI, "urea"): twin})

        assert _inputs(_soy(sp), "technosphere")[twin] == pytest.approx(0.02)
        assert stats["inputs_to_rebuilt_unit_copy"] == 1

    def test_stats_and_provenance_tag(self, rebuilder):
        sp = FakeSimaProImporter(data=_parsed())

        stats = rebuilder.apply(sp)

        assert stats["recipes"] == 1
        assert stats["rebuilt"] == 1
        assert stats["repointed"] == 1
        assert stats["exchanges_from_ecoinvent"] == 4
        assert _soy(sp)["tags"]["rebuilt_from"] == f"{EI}:soy-go"


class TestMix:
    def test_a_mix_takes_nothing_from_ecoinvent(self, settings, rebuilder):
        AdaptedRecipes(recipes=(_recipe(source=None, remove=(), repoint=()),)).dump(
            settings.paths.adapted_processes_json
        )
        sp = FakeSimaProImporter(data=_parsed())
        before = len(_soy(sp)["exchanges"])

        stats = rebuilder.apply(sp)

        assert len(_soy(sp)["exchanges"]) == before
        assert stats["mixes"] == 1 and stats["rebuilt"] == 0


class TestNothingToDo:
    def test_no_recipe_file(self, settings, rebuilder):
        settings.paths.adapted_processes_json.unlink()
        sp = FakeSimaProImporter(data=_parsed())

        assert rebuilder.apply(sp)["rebuilt"] == 0

    def test_no_snapshot(self, settings, rebuilder):
        settings.paths.ecoinvent_exchanges_parquet.unlink()
        sp = FakeSimaProImporter(data=_parsed())

        assert rebuilder.apply(sp)["rebuilt"] == 0


class TestRecipeDoesNotFit:
    def test_source_activity_unknown_to_the_catalog(self, settings, rebuilder):
        other = ActivityIdentity("soybean production", "soybean", "AR")
        AdaptedRecipes(recipes=(_recipe(source=other),)).dump(settings.paths.adapted_processes_json)

        with pytest.raises(AdaptedRecipeError, match="not found in the catalog"):
            rebuilder.apply(FakeSimaProImporter(data=_parsed()))

    def test_block_missing_from_the_parsed_csv(self, rebuilder):
        with pytest.raises(AdaptedRecipeError, match="not in the parsed CSV"):
            rebuilder.apply(FakeSimaProImporter(data=[]))

    def test_removed_exchange_not_in_the_source(self, settings, rebuilder):
        recipe = _recipe(remove=(SourceRow(flow="no-such-flow"),))
        AdaptedRecipes(recipes=(recipe,)).dump(settings.paths.adapted_processes_json)

        with pytest.raises(AdaptedRecipeError, match="not in the source"):
            rebuilder.apply(FakeSimaProImporter(data=_parsed(recipe=recipe)))

    def test_placeholder_line_missing(self, rebuilder):
        data = _parsed()
        data[0]["exchanges"] = data[0]["exchanges"][:2]

        with pytest.raises(AdaptedRecipeError, match="not in the parsed block"):
            rebuilder.apply(FakeSimaProImporter(data=data))

    def test_product_line_missing(self, rebuilder):
        data = _parsed()
        data[0]["exchanges"] = data[0]["exchanges"][1:]

        with pytest.raises(AdaptedRecipeError, match="product line is not in the parsed block"):
            rebuilder.apply(FakeSimaProImporter(data=data))
