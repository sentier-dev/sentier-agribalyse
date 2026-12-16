"""``SimaProImporter`` re-parses when an input of the parsed text changed."""

from __future__ import annotations

import lzma

import pytest

from transforms import ActivityIdentity, AdaptedRecipe, AdaptedRecipes, SimaProImporter
from transforms.sp_csv_parser import ParsedSimaProCsv
from transforms.stable_codes import StableCodeAssigner

EXPORT = (
    b"{SimaPro 9.6.0.1}\r\n\r\n"
    b"Process\r\n\r\nProducts\r\nBread {FR}| baking | Cut-off, U;kg;1;100;not defined;Cat;\r\n\r\n"
    b"End\r\n\r\n"
)


def _write_recipes(settings, amount: str = "3,0E-5") -> None:
    name = "Soybean {BR-GO}| soybean production | Cut-off, U - Adapted from Ecoinvent U"
    recipe = AdaptedRecipe(
        name=name,
        identifier="AGB0001",
        category_type="material",
        section="Products",
        product=(name, "kg", "1", "100", "not defined", "Cat"),
        source=ActivityIdentity("soybean production", "soybean", "BR-GO"),
        lines=(("Emissions to soil", (("Chlorpyrifos", "agricultural", "kg", amount),)),),
    )
    AdaptedRecipes(recipes=(recipe,)).dump(settings.paths.adapted_processes_json)


@pytest.fixture
def parses(settings, monkeypatch) -> list[bytes]:
    """The text each parse was handed; the parser itself is a stand-in."""
    seen: list[bytes] = []

    class _Parser:
        def __init__(self, csv_path, database_name):
            self.csv_path = csv_path

        def parse(self):
            seen.append(self.csv_path.read_bytes())
            # Codes derived as a real parse derives them, so only the stamp
            # decides whether the parse is reused.
            return ParsedSimaProCsv(
                db_name="agb", data=[], parameters=[], code_scheme=StableCodeAssigner.SCHEME
            )

    monkeypatch.setattr("transforms.importer.SimaProCsvParser", _Parser)
    settings.paths.agribalyse_csv_ecoinvent_free_xz.write_bytes(lzma.compress(EXPORT))
    return seen


def test_an_unchanged_input_reuses_the_parse(settings, parses):
    _write_recipes(settings)
    SimaProImporter(settings=settings).load()

    SimaProImporter(settings=settings).load()

    assert len(parses) == 1


def test_a_recipe_only_change_forces_a_fresh_parse(settings, parses):
    _write_recipes(settings)
    SimaProImporter(settings=settings).load()

    _write_recipes(settings, amount="4,0E-5")
    SimaProImporter(settings=settings).load()

    assert len(parses) == 2
    assert b"4,0E-5" in parses[1]


def test_a_cache_written_before_the_stamp_is_parsed_again(settings, parses):
    import pickle

    cache = settings.paths.importer_cache_pkl
    cache.parent.mkdir(parents=True, exist_ok=True)
    parsed = ParsedSimaProCsv(
        db_name="agb", data=[], parameters=[], code_scheme=StableCodeAssigner.SCHEME
    )
    cache.write_bytes(pickle.dumps(parsed))

    SimaProImporter(settings=settings).load()

    assert len(parses) == 1
