"""``AdaptationDeriver`` — what ADEME changed in an adapted dataset, and nothing else."""

from __future__ import annotations

from typing import ClassVar

import pandas as pd
import pytest

from matching.ecoinvent_catalog import EcoinventActivityRef, EcoinventCatalog
from tests.fixtures.builders import make_registry, make_unit_aliases_df
from transforms import ActivityIdentity, AdaptationDeriver, SourceRow, Substitute

EI = "ecoinvent-3.9.1-cutoff"
BIO = "ecoinvent-3.9.1-biosphere"

SOY = "Soybean {BR-GO}| soybean production | Cut-off, U - Adapted from Ecoinvent U"
UREA = "Urea {GLO}| market for urea | Cut-off, S - Copied from Ecoinvent U"
LORRY = "Transport, lorry {GLO}| market for transport, lorry | Cut-off, S - Copied from Ecoinvent U"
POWER_FR = (
    "Electricity, medium voltage {FR}| market for electricity, medium voltage | Cut-off, S - "
    "Copied from Ecoinvent U"
)
COMPOST = "Compost {FR}| composting | Cut-off, U"


def _ref(code, name, location, product, unit="kilogram") -> EcoinventActivityRef:
    return EcoinventActivityRef(
        db=EI, code=code, name=name, unit=unit, location=location, reference_product=product
    )


POWER = "electricity, medium voltage"
CATALOG = EcoinventCatalog(
    db_names=(EI,),
    activities=(
        _ref("soy-go", "soybean production", "BR-GO", "soybean"),
        _ref("soy-us", "soybean production", "US", "soybean"),
        _ref("urea", "market for urea", "GLO", "urea"),
        _ref("lorry", "market for transport, lorry", "GLO", "transport, lorry", "ton kilometer"),
        _ref("power-br", f"market for {POWER}", "BR", POWER, "kilowatt hour"),
        _ref("power-fr", f"market for {POWER}", "FR", POWER, "kilowatt hour"),
        _ref("water", "market for irrigation", "BR", "irrigation", "cubic meter"),
    ),
)
FLOWS = {
    "co2-air": ("air", "kilogram"),
    "chlor-soil": ("soil", "kilogram"),
    "water-res": ("natural resource", "cubic meter"),
}


def _exchanges(production: float = 1.0) -> pd.DataFrame:
    rows = [
        ("soy-go", EI, "soy-go", production, "production"),
        ("soy-go", EI, "urea", 0.02, "technosphere"),
        ("soy-go", EI, "lorry", 0.1, "technosphere"),
        ("soy-go", EI, "power-br", 0.5, "technosphere"),
        ("soy-go", EI, "water", 0.004, "technosphere"),
        ("soy-go", BIO, "co2-air", 0.3, "biosphere"),
        ("soy-go", BIO, "chlor-soil", 0.0202, "biosphere"),
        ("soy-go", BIO, "water-res", 2.0, "biosphere"),
    ]
    return pd.DataFrame(
        [
            {
                "output_database": EI,
                "output_code": out,
                "input_database": db,
                "input_code": code,
                "amount": amount * (production if kind != "production" else 1.0),
                "type": kind,
            }
            for out, db, code, amount, kind in rows
        ]
    )


def _block(
    *,
    name: str = SOY,
    type_: str = "Unit process",
    comment: str = "",
    materials: tuple[str, ...] = (
        f"{UREA};kg;0,02;Lognormal;1,2;0;0;ecoinvent comment",
        f"{LORRY};tkm;0,25;Undefined;0;0;0;",
        f"{COMPOST};kg;0,7;Undefined;0;0;0;",
        "Irrigation {BR}| market for irrigation | Cut-off, S - Copied from Ecoinvent U;m3;0,004",
    ),
    electricity: tuple[str, ...] = (f"{POWER_FR};kWh;0,5;Undefined;0;0;0;",),
    air: tuple[str, ...] = ("Carbon dioxide, fossil;low. pop.;kg;0,3;Undefined;0;0;0;",),
    soil: tuple[str, ...] = ("Chlorpyrifos;agricultural;kg;3,0E-5;Undefined;0;0;0;ADEME",),
    parameters: tuple[str, ...] = (),
) -> bytes:
    def section(header: str, lines: tuple[str, ...]) -> str:
        return header + "\r\n" + "".join(line + "\r\n" for line in lines) + "\r\n"

    text = (
        "{SimaPro 9.6.0.1}\r\n\r\nProcess\r\n\r\n"
        + section("Category type", ("material",))
        + section("Process identifier", ("AGB0001",))
        + section("Type", (type_,))
        + section("Comment", (comment,) if comment else ())
        + section("Products", (f"{name};kg;1;100;not defined;Others\\Adapted;a comment",))
        + section("Materials/fuels", materials)
        + section("Electricity/heat", electricity)
        + section("Emissions to air", air)
        + section("Emissions to soil", soil)
        + section("Final waste flows", ("Waste mass;;kg;1,5E-5;Undefined;0;0;0;",))
        + section("Input parameters", parameters)
        + "End\r\n\r\n"
    )
    return text.encode("latin-1")


@pytest.fixture
def deriver(settings) -> AdaptationDeriver:
    registry = make_registry(
        settings,
        unit_aliases=make_unit_aliases_df(
            [
                {"alias": "kg", "canonical": "kilogram"},
                {"alias": "kWh", "canonical": "kilowatt hour"},
                {"alias": "tkm", "canonical": "ton kilometer"},
            ]
        ),
    )
    return AdaptationDeriver(
        catalog=CATALOG,
        ei_db=EI,
        exchanges=_exchanges(),
        flows=FLOWS,
        unit_converter=registry.unit_converter,
        max_explicit_share=0.5,
    )


def _only(recipes):
    assert len(recipes.recipes) == 1, recipes.not_rebuilt
    return recipes.recipes[0]


class TestRecipe:
    def test_source_is_the_ecoinvent_activity_of_the_same_product_and_location(self, deriver):
        recipe = _only(deriver.derive(_block()))

        assert recipe.source == ActivityIdentity("soybean production", "soybean", "BR-GO")
        assert recipe.identifier == "AGB0001"
        assert recipe.product == (SOY, "kg", "1", "100", "not defined", "Others\\Adapted")

    def test_only_lines_with_ademe_amounts_are_written(self, deriver):
        recipe = _only(deriver.derive(_block()))

        assert dict(recipe.lines) == {
            "Materials/fuels": ((LORRY, "tkm", "0,25"), (COMPOST, "kg", "0,7")),
            "Emissions to soil": (("Chlorpyrifos", "agricultural", "kg", "3,0E-5"),),
        }

    def test_no_comment_of_the_export_is_copied(self, deriver):
        recipe = _only(deriver.derive(_block()))

        assert "ecoinvent comment" not in str(recipe.to_json())
        assert "a comment" not in str(recipe.to_json())

    def test_same_amount_from_another_provider_is_a_repoint(self, deriver):
        recipe = _only(deriver.derive(_block()))

        (repoint,) = recipe.repoint
        assert repoint.to == POWER_FR
        assert repoint.unit == "kWh"
        assert repoint.section == "Electricity/heat"
        assert repoint.row == SourceRow(
            activity=ActivityIdentity(f"market for {POWER}", POWER, "BR")
        )

    def test_changed_and_dropped_source_exchanges_are_removed(self, deriver):
        recipe = _only(deriver.derive(_block()))

        assert set(recipe.remove) == {
            SourceRow(
                activity=ActivityIdentity("market for transport, lorry", "transport, lorry", "GLO")
            ),
            SourceRow(flow="chlor-soil"),
            SourceRow(flow="water-res"),
        }

    def test_units_the_registry_cannot_relate_count_as_the_same_unit(self, deriver):
        """``m3`` against ``cubic meter`` without a conversion row: the
        irrigation amount equals ecoinvent's and must not be written."""
        recipe = _only(deriver.derive(_block()))

        written = [line for _, lines in recipe.lines for line in lines]
        assert not any("Irrigation" in line[0] for line in written)

    def test_an_input_that_is_another_adapted_dataset_keeps_its_name(self, deriver):
        adapted_urea = "Urea {GLO}| market for urea | Cut-off, U - Adapted from Ecoinvent U"
        raw = _block(materials=(f"{adapted_urea};kg;0,02;Undefined;0;0;0;",))

        recipe = _only(deriver.derive(raw))

        assert [r.to for r in recipe.repoint if "Urea" in r.to] == [adapted_urea]

    def test_reference_amount_of_the_source_is_normalised(self, settings, deriver):
        scaled = AdaptationDeriver(
            catalog=CATALOG,
            ei_db=EI,
            exchanges=_exchanges(production=4.0),
            flows=FLOWS,
            unit_converter=deriver.unit_converter,
            max_explicit_share=0.5,
        )

        assert _only(scaled.derive(_block())).lines == _only(deriver.derive(_block())).lines


class TestScale:
    def test_a_common_factor_on_the_inputs_is_a_scale_not_new_amounts(self, deriver):
        raw = _block(
            materials=(
                f"{UREA};kg;0,05;Undefined;0;0;0;",
                f"{LORRY};tkm;0,25;Undefined;0;0;0;",
                "Irrigation {BR}| market for irrigation | Cut-off, S - Copied from Ecoinvent U"
                ";m3;0,01",
            ),
            electricity=(),
            air=("Carbon dioxide, fossil;low. pop.;kg;0,75;Undefined;0;0;0;",),
            soil=("Chlorpyrifos;agricultural;kg;0,0505;Undefined;0;0;0;",),
        )

        recipe = _only(deriver.derive(raw))

        assert recipe.scale == pytest.approx(2.5)
        assert recipe.lines == ()


class TestNotRebuilt:
    def _reason(self, deriver, raw: bytes) -> str:
        recipes = deriver.derive(raw)
        assert recipes.recipes == ()
        (skipped,) = recipes.not_rebuilt
        return skipped.reason

    def test_aggregated_inventories_are_never_derived(self, deriver):
        assert self._reason(deriver, _block(type_="System")) == "aggregated inventory"

    def test_a_block_whose_amounts_use_parameters_is_left_out(self, deriver):
        raw = _block(
            parameters=("share;0,5;Undefined;1;0;0;No;",),
            soil=("Chlorpyrifos;agricultural;kg;share*6,0E-5;Undefined;0;0;0;ADEME",),
        )

        assert self._reason(deriver, raw) == "parameters"

    def test_no_source_activity(self, deriver):
        name = "Quinoa {PE}| quinoa production | Cut-off, U - Adapted from Ecoinvent U"

        assert self._reason(deriver, _block(name=name)) == "no ecoinvent source found"

    def test_a_block_that_is_mostly_ademe_values_gets_no_recipe(self, deriver):
        raw = _block(
            materials=(f"{UREA};kg;0,9;Undefined;0;0;0;", f"{COMPOST};kg;0,7;Undefined;0;0;0;"),
            electricity=(),
            air=("Carbon dioxide, fossil;low. pop.;kg;0,11;Undefined;0;0;0;",),
        )

        assert self._reason(deriver, raw) == "mostly ADEME values or another source"

    def test_a_block_documented_as_ademes_own_is_exempt_from_that_rule(self, deriver):
        raw = _block(
            materials=(f"{UREA};kg;0,9;Undefined;0;0;0;", f"{COMPOST};kg;0,7;Undefined;0;0;0;"),
            electricity=(),
            air=("Carbon dioxide, fossil;low. pop.;kg;0,11;Undefined;0;0;0;",),
        )
        exempt = AdaptationDeriver(
            catalog=CATALOG,
            ei_db=EI,
            exchanges=_exchanges(),
            flows=FLOWS,
            unit_converter=deriver.unit_converter,
            max_explicit_share=0.5,
            own_values=frozenset({"AGB0001"}),
        )

        assert _only(exempt.derive(raw)).n_explicit_amounts == 4

    def test_an_amount_within_one_percent_of_ecoinvents_is_ecoinvents(self, deriver):
        """0.02 rounded from 0.0201: not a change, and not to be written."""
        raw = _block(
            materials=(
                f"{UREA};kg;0,0201;Undefined;0;0;0;",
                f"{LORRY};tkm;0,25;Undefined;0;0;0;",
            )
        )

        written = [line for _, lines in _only(deriver.derive(raw)).lines for line in lines]

        assert not any("Urea" in line[0] for line in written)

    def test_blocks_without_the_marker_are_ignored(self, deriver):
        recipes = deriver.derive(_block(name="Bread {FR}| baking | Cut-off, U"))

        assert recipes.recipes == () and recipes.not_rebuilt == ()


class TestSourceFromComment:
    def test_another_location_named_in_the_comment(self, deriver):
        name = "Soybean {FR}| soybean production | Cut-off, U - Adapted from Ecoinvent U"
        comment = (
            "AGRIBALYSE v3.2 dataset, 2024.original ecoinvent name: Soybean {BR-GO}| soybean "
            "production | Cut-off, UThis dataset represents"
        )

        recipe = _only(deriver.derive(_block(name=name, comment=comment)))

        assert recipe.source.location == "BR-GO"


class TestRepeatedAmount:
    """A line ADEME added with an amount the source already has."""

    def test_a_second_flow_at_ecoinvents_amount_is_a_copy_without_amount(self, deriver):
        raw = _block(
            air=(
                "Carbon dioxide, fossil;low. pop.;kg;0,3;Undefined;0;0;0;",
                "Carbon dioxide, biogenic;high. pop.;kg;0,3;Undefined;0;0;0;",
            )
        )

        recipe = _only(deriver.derive(raw))

        (copy,) = [r for r in recipe.repoint if r.copy]
        assert copy.row == SourceRow(flow="co2-air")
        assert (copy.to, copy.subcompartment, copy.unit) == (
            "Carbon dioxide, biogenic",
            "high. pop.",
            "kg",
        )
        assert "Emissions to air" not in dict(recipe.lines)
        assert SourceRow(flow="co2-air") not in recipe.remove

    def test_an_emission_moved_to_another_compartment_is_a_copy(self, deriver):
        """ecoinvent's soil amount written as an emission to air."""
        raw = _block(
            air=(
                "Carbon dioxide, fossil;low. pop.;kg;0,3;Undefined;0;0;0;",
                "Chlorpyrifos;low. pop.;kg;0,0202;Undefined;0;0;0;",
            ),
            soil=(),
        )

        recipe = _only(deriver.derive(raw))

        (copy,) = [r for r in recipe.repoint if r.copy]
        assert copy.row == SourceRow(flow="chlor-soil")
        assert copy.section == "Emissions to air"
        assert "Emissions to air" not in dict(recipe.lines)

    def test_a_near_miss_in_another_compartment_is_not_a_copy(self, deriver):
        raw = _block(
            air=(
                "Carbon dioxide, fossil;low. pop.;kg;0,3;Undefined;0;0;0;",
                "Chlorpyrifos;low. pop.;kg;0,0203;Undefined;0;0;0;",
            ),
            soil=(),
        )

        recipe = _only(deriver.derive(raw))

        assert [r for r in recipe.repoint if r.copy] == []
        assert dict(recipe.lines)["Emissions to air"] == (
            ("Chlorpyrifos", "low. pop.", "kg", "0,0203"),
        )

    def test_an_input_repeated_as_a_waste_treatment_is_a_copy(self, deriver):
        waste = "Waste urea {GLO}| treatment of waste urea | Cut-off, U"
        raw = _block(
            materials=(f"{UREA};kg;0,02;Undefined;0;0;0;", f"{waste};kg;0,02;Undefined;0;0;0;")
        )

        recipe = _only(deriver.derive(raw))

        (copy,) = [r for r in recipe.repoint if r.copy]
        assert copy.to == waste
        assert copy.row.activity == ActivityIdentity("market for urea", "urea", "GLO")
        assert not any(waste in line[0] for _, lines in recipe.lines for line in lines)


class TestMix:
    NAME = "Soybean, cut-off date 2008 {BR}| market | Cut-off, U - Adapted from Ecoinvent"

    def _mix(self, *materials: str) -> bytes:
        return _block(name=self.NAME, materials=materials, electricity=(), air=(), soil=())

    def test_a_mix_of_adapted_datasets_is_written_whole_and_has_no_source(self, deriver):
        raw = self._mix(f"{SOY};kg;0,15;Undefined;0;0;0;", f"{SOY};kg;0,85;Undefined;0;0;0;")

        recipe = _only(deriver.derive(raw))

        assert recipe.source is None
        assert dict(recipe.lines) == {"Materials/fuels": ((SOY, "kg", "0,15"), (SOY, "kg", "0,85"))}

    def test_an_expression_is_written_as_its_value(self, deriver):
        """``0,44*0`` would carry ecoinvent's 0.44 into the file."""
        raw = self._mix(f"{SOY};kg;3/20;Undefined;0;0;0;", f"{LORRY};tkm;0,44*0;Undefined;0;0;0;")

        recipe = _only(deriver.derive(raw))

        assert dict(recipe.lines) == {"Materials/fuels": ((SOY, "kg", "0,15"),)}
        assert "0,44" not in str(recipe.to_json())

    def test_an_ecoinvent_input_with_an_amount_is_not_a_mix(self, deriver):
        raw = self._mix(f"{SOY};kg;0,5;Undefined;0;0;0;", f"{LORRY};tkm;0,44;Undefined;0;0;0;")

        recipes = deriver.derive(raw)

        assert recipes.recipes == ()
        assert recipes.not_rebuilt[0].reason == "no ecoinvent source found"


class TestNumber:
    @pytest.mark.parametrize(
        ("text", "value"),
        [("0,25", 0.25), ("3,0E-5", 3e-5), ("3/20", 0.15), ("-(1+1)*2", -4.0), (" 7 ", 7.0)],
    )
    def test_reads_decimal_commas_and_plain_arithmetic(self, text, value):
        assert AdaptationDeriver._number(text) == pytest.approx(value)

    @pytest.mark.parametrize("text", ["", "share*2", "1/0", "__import__('os')", "2**8"])
    def test_anything_else_is_not_a_number(self, text):
        assert AdaptationDeriver._number(text) is None


class TestAggregated:
    """An aggregated block has no lines to compare: its recipe comes from a
    curated description of what ADEME changed."""

    SPEC: ClassVar[dict] = {
        "identifier": "AGB0001",
        "source": {"name": "soybean production", "location": "BR-GO"},
        "repoint": [
            {
                "reference_product": POWER,
                "to": {"name": f"market for {POWER}", "location": "FR"},
            }
        ],
        "remove": [{"reference_product": "urea"}],
        "remove_flows": [{"name": "Chlorpyrifos"}],
        "set": [{"reference_product": "irrigation", "amount": 0.001}],
        "note": "ADEME: electricity, medium voltage {FR}; urea removed.",
    }

    def _deriver(self, deriver, spec: dict | None = None) -> AdaptationDeriver:
        return AdaptationDeriver(
            catalog=CATALOG,
            ei_db=EI,
            exchanges=_exchanges(),
            flows=FLOWS,
            unit_converter=deriver.unit_converter,
            aggregated={"AGB0001": spec or self.SPEC},
            flow_names={"co2-air": "Carbon dioxide, fossil", "chlor-soil": "Chlorpyrifos"},
        )

    def test_without_a_description_an_aggregated_block_gets_no_recipe(self, deriver):
        recipes = deriver.derive(_block(type_="System"))

        assert recipes.recipes == ()

    def test_the_description_is_expanded_against_the_source_activity(self, deriver):
        recipe = _only(self._deriver(deriver).derive(_block(type_="System")))

        assert recipe.source == ActivityIdentity("soybean production", "soybean", "BR-GO")
        assert recipe.note == "ADEME: electricity, medium voltage {FR}; urea removed."
        assert set(recipe.remove) == {
            SourceRow(activity=ActivityIdentity("market for urea", "urea", "GLO")),
            SourceRow(flow="chlor-soil"),
        }
        assert set(recipe.substitute) == {
            Substitute(
                row=SourceRow(activity=ActivityIdentity(f"market for {POWER}", POWER, "BR")),
                activity=ActivityIdentity(f"market for {POWER}", POWER, "FR"),
            ),
            Substitute(
                row=SourceRow(
                    activity=ActivityIdentity("market for irrigation", "irrigation", "BR")
                ),
                amount=0.001,
            ),
        }

    def test_a_description_also_serves_a_unit_process(self, deriver):
        """Small-fish canning without the can: ADEME's lines do not pair one by one."""
        described = self._deriver(deriver)

        assert _only(described.derive(_block())) == _only(described.derive(_block(type_="System")))

    def test_nothing_of_the_aggregated_block_is_copied(self, deriver):
        recipe = _only(self._deriver(deriver).derive(_block(type_="System")))

        assert recipe.lines == ()
        assert recipe.repoint == ()

    def test_a_statement_that_matches_no_input_is_an_error(self, deriver):
        spec = {**self.SPEC, "remove": [{"reference_product": "compost"}]}

        with pytest.raises(ValueError, match="no input 'compost' to remove"):
            self._deriver(deriver, spec).derive(_block(type_="System"))

    def test_a_flow_the_source_does_not_have_is_an_error(self, deriver):
        spec = {**self.SPEC, "remove_flows": [{"name": "Methane, fossil"}]}

        with pytest.raises(ValueError, match="no flow 'Methane, fossil'"):
            self._deriver(deriver, spec).derive(_block(type_="System"))

    def test_the_source_must_name_exactly_one_activity(self, deriver):
        spec = {**self.SPEC, "source": {"name": "soybean production", "location": "AR"}}

        with pytest.raises(ValueError, match="0 ecoinvent activities match"):
            self._deriver(deriver, spec).derive(_block(type_="System"))

    def test_markets_only_leaves_a_treatment_of_the_same_product_alone(self, deriver):
        spec = {
            "source": self.SPEC["source"],
            "repoint": [
                {
                    "reference_product": POWER,
                    "markets_only": True,
                    "to": {"name": f"market for {POWER}", "location": "FR"},
                }
            ],
        }

        recipe = _only(self._deriver(deriver, spec).derive(_block(type_="System")))

        assert len(recipe.substitute) == 1


SOY_ORIGINAL = "Soybean {BR-GO}| soybean production | Cut-off, U"


class TestWrapperForm:
    """AGB 4.0: an adapted dataset is one unit of its ecoinvent original plus
    ADEME's override rows. A row that cancels a source exchange is written as
    a removal; the source amount never reaches the recipe."""

    def _wrapper(self, **kwargs) -> bytes:
        defaults = {
            "materials": (f"{SOY_ORIGINAL};kg;1;Undefined;0;0;0;",),
            "electricity": (),
            "air": (),
            "soil": ("Chlorpyrifos;agricultural;kg;-2,02E-2;Undefined;0;0;0;Original amount was",),
        }
        return _block(**{**defaults, **kwargs})

    def test_a_cancelling_row_becomes_a_removal_without_amount(self, deriver):
        recipe = _only(deriver.derive(self._wrapper()))

        assert recipe.source == ActivityIdentity("soybean production", "soybean", "BR-GO")
        assert recipe.scale == 1.0
        assert recipe.remove == (SourceRow(flow="chlor-soil"),)
        assert recipe.repoint == ()
        assert recipe.lines == ()
        assert "0202" not in str(recipe.to_json()) and "2,02" not in str(recipe.to_json())

    def test_a_row_that_cancels_nothing_is_ademes_own_line(self, deriver):
        block = self._wrapper(
            soil=(
                "Chlorpyrifos;agricultural;kg;-2,02E-2;Undefined;0;0;0;",
                "Copper, ion;agricultural;kg;3,0E-7;Undefined;0;0;0;",
            )
        )

        recipe = _only(deriver.derive(block))

        assert recipe.lines == (
            ("Emissions to soil", (("Copper, ion", "agricultural", "kg", "3,0E-7"),)),
        )

    def test_an_extra_input_is_kept_as_ademes_line(self, deriver):
        block = self._wrapper(
            materials=(
                f"{SOY_ORIGINAL};kg;1;Undefined;0;0;0;",
                f"{COMPOST};kg;0,7;Undefined;0;0;0;",
            ),
            soil=(),
        )

        recipe = _only(deriver.derive(block))

        assert recipe.remove == ()
        assert recipe.lines == (("Materials/fuels", ((COMPOST, "kg", "0,7"),)),)

    def test_the_share_of_the_original_scales_the_dataset(self, deriver):
        block = self._wrapper(
            materials=(f"{SOY_ORIGINAL};kg;0,5;Undefined;0;0;0;",),
            soil=("Chlorpyrifos;agricultural;kg;-1,01E-2;Undefined;0;0;0;",),
        )

        recipe = _only(deriver.derive(block))

        assert recipe.scale == 0.5
        assert recipe.remove == (SourceRow(flow="chlor-soil"),)

    def test_a_full_block_is_not_taken_for_a_wrapper(self, deriver):
        recipe = _only(deriver.derive(_block()))

        assert recipe.repoint  # the standard path found the French electricity repoint

    def test_a_cancelled_input_that_returns_from_another_provider_is_a_repoint(self, deriver):
        block = self._wrapper(
            soil=(),
            electricity=(
                "Electricity, medium voltage {BR}| market for electricity, medium voltage "
                "| Cut-off, U;kWh;-0,5;Undefined;0;0;0;",
                "Electricity, medium voltage {FR}| market for electricity, medium voltage "
                "| Cut-off, U;kWh;0,5;Undefined;0;0;0;Flow location modified",
            ),
        )

        recipe = _only(deriver.derive(block))

        assert recipe.remove == ()
        assert [(r.row.activity.location, r.to.split("|")[0].strip()) for r in recipe.repoint] == [
            ("BR", "Electricity, medium voltage {FR}")
        ]
        assert recipe.lines == ()

    def test_a_dataset_moved_to_another_location_wraps_the_input_of_its_own_product(self, deriver):
        block = self._wrapper(
            name="Soybean {AR}| soybean production | Cut-off, U - Adapted from Ecoinvent U",
            materials=(
                f"{SOY_ORIGINAL};kg;1;Undefined;0;0;0;",
                f"{COMPOST};kg;0,7;Undefined;0;0;0;",
            ),
        )

        recipe = _only(deriver.derive(block))

        assert recipe.source == ActivityIdentity("soybean production", "soybean", "BR-GO")

    def test_parameters_no_amount_uses_do_not_block_a_recipe(self, deriver):
        block = self._wrapper(parameters=("DQI_P_Farm;1,5;Undefined;1;0;0;No;data quality",))

        assert _only(deriver.derive(block)).remove == (SourceRow(flow="chlor-soil"),)

    def test_an_exact_opposite_of_an_input_cancels_it_whatever_its_name(self, deriver):
        block = self._wrapper(
            soil=(),
            materials=(
                f"{SOY_ORIGINAL};kg;1;Undefined;0;0;0;",
                "Urea {TH}| a market ecoinvent no longer has | Cut-off, U;kg;-0,02;Undefined;0;0;0;",
            ),
        )

        recipe = _only(deriver.derive(block))

        assert [r.activity.name for r in recipe.remove] == ["market for urea"]
        assert recipe.lines == ()


class TestCategoryMarkedBlocks:
    """AGB 4.0 files some datasets under an ecoinvent library category
    without the name suffix; the stripper removes them, so they need a recipe."""

    def _filed(self, category: str, **kwargs) -> bytes:
        raw = _block(
            name="Soybean, cut-off date 2020 {BR} U", electricity=(), air=(), soil=(), **kwargs
        )
        return raw.replace(b"Others\\Adapted;a comment", category.encode("latin-1") + b";")

    def test_a_mix_of_adapted_datasets_filed_under_the_category_gets_a_recipe(self, deriver):
        raw = self._filed(
            "Others\\Adapted from Ecoinvent cut-off U", materials=(f"{SOY};kg;1;Undefined;0;0;0;",)
        )

        recipe = _only(deriver.derive(raw))

        assert recipe.source is None
        assert recipe.lines == (("Materials/fuels", ((SOY, "kg", "1"),)),)

    def test_ademes_own_mix_misfiled_as_a_copy_gets_a_recipe(self, deriver):
        raw = self._filed(
            "Others\\Copied from Ecoinvent cut-off U",
            materials=(f"{COMPOST};kg;0,7;Undefined;0;0;0;",),
        )

        assert _only(deriver.derive(raw)).lines == (("Materials/fuels", ((COMPOST, "kg", "0,7"),)),)

    def test_a_block_without_any_marker_is_not_derived(self, deriver):
        raw = self._filed("Agricultural\\Food", materials=(f"{COMPOST};kg;0,7;Undefined;0;0;0;",))

        recipes = deriver.derive(raw)

        assert recipes.recipes == () and recipes.not_rebuilt == ()


class TestDeletedShells:
    def test_a_block_on_the_deletion_list_is_restated_as_an_empty_shell(self, deriver):
        from dataclasses import replace

        recipe = _only(replace(deriver, deleted=frozenset({"AGB0001"})).derive(_block()))

        assert recipe.source is None
        assert recipe.lines == () and recipe.remove == () and recipe.repoint == ()
        assert recipe.note == AdaptationDeriver.SHELL_NOTE


class TestCuratedMix:
    def test_a_curated_mix_is_written_from_its_description(self, deriver):
        from dataclasses import replace

        spec = {"lines": {"Materials/fuels": [[SOY, "kg", "0,34"]]}, "note": "ADEME shares"}

        recipe = _only(replace(deriver, mixes={"AGB0001": spec}).derive(_block()))

        assert recipe.source is None
        assert recipe.lines == (("Materials/fuels", ((SOY, "kg", "0,34"),)),)
        assert recipe.note == "ADEME shares"


class TestRenamedOrMovedDataset:
    """ADEME gave the dataset a product name or a location ecoinvent does not
    have; the activity name still identifies the source."""

    def test_a_longer_product_name_resolves_to_the_activity_of_its_base_product(self, deriver):
        name = "Soybean, cut-off date 2008, conventional {BR-GO}| soybean production | Cut-off, U - Adapted from Ecoinvent U"

        recipe = _only(deriver.derive(_block(name=name)))

        assert recipe.source == ActivityIdentity("soybean production", "soybean", "BR-GO")

    def test_a_location_ecoinvent_lacks_falls_back_to_the_rest_of_world_activity(self, settings):
        registry = make_registry(
            settings,
            unit_aliases=make_unit_aliases_df(
                [
                    {"alias": "kg", "canonical": "kilogram"},
                    {"alias": "kWh", "canonical": "kilowatt hour"},
                    {"alias": "tkm", "canonical": "ton kilometer"},
                ]
            ),
        )
        catalog = EcoinventCatalog(
            db_names=(EI,),
            activities=(
                *CATALOG.activities,
                _ref("soy-row", "soybean production", "RoW", "soybean"),
            ),
        )
        exchanges = pd.concat(
            [_exchanges(), _exchanges().replace({"soy-go": "soy-row"})], ignore_index=True
        )
        deriver = AdaptationDeriver(
            catalog=catalog,
            ei_db=EI,
            exchanges=exchanges,
            flows=FLOWS,
            unit_converter=registry.unit_converter,
            max_explicit_share=0.5,
        )
        name = "Soybean {AR}| soybean production | Cut-off, U - Adapted from Ecoinvent"

        recipe = _only(deriver.derive(_block(name=name)))

        assert recipe.source == ActivityIdentity("soybean production", "soybean", "RoW")
