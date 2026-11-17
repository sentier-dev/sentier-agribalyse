"""``AgribalyseCsvSource`` — full export when present, ecoinvent-free otherwise."""

from __future__ import annotations

import lzma
import os

import pytest

from transforms import (
    ActivityIdentity,
    AdaptedRecipe,
    AdaptedRecipes,
    AgribalyseCsvMissingError,
    AgribalyseCsvSource,
    SimaproBlockReader,
)

PAYLOAD = b"{SimaPro 9.6.0.1}\r\nProcess\r\n\r\nEnd\r\n"


def _write_xz(settings, payload: bytes = PAYLOAD) -> None:
    settings.paths.agribalyse_csv_ecoinvent_free_xz.write_bytes(lzma.compress(payload))


class TestVariant:
    def test_full_csv_wins_when_present(self, settings):
        settings.paths.agribalyse_csv.write_bytes(b"full")
        _write_xz(settings)

        source = AgribalyseCsvSource(settings=settings)

        assert source.variant == "full"
        assert source.path() == settings.paths.agribalyse_csv

    def test_falls_back_to_the_ecoinvent_free_file(self, settings):
        _write_xz(settings)

        source = AgribalyseCsvSource(settings=settings)

        assert source.variant == "ecoinvent-free"
        assert source.path() == settings.paths.agribalyse_csv_ecoinvent_free_cache
        assert source.path().read_bytes() == PAYLOAD

    def test_neither_file_raises_with_both_names(self, settings):
        source = AgribalyseCsvSource(settings=settings)

        assert source.variant is None
        with pytest.raises(AgribalyseCsvMissingError, match=r"AGB32_ecoinvent_free\.CSV\.xz"):
            source.path()


class TestDecompression:
    def test_reuses_the_decompressed_copy(self, settings):
        _write_xz(settings)
        source = AgribalyseCsvSource(settings=settings)
        first = source.path().stat().st_mtime_ns

        assert source.path().stat().st_mtime_ns == first

    def test_refreshes_when_the_xz_is_newer(self, settings):
        _write_xz(settings)
        source = AgribalyseCsvSource(settings=settings)
        cached = source.path()
        _write_xz(settings, PAYLOAD + b"more\r\n")
        newer = cached.stat().st_mtime + 10
        os.utime(settings.paths.agribalyse_csv_ecoinvent_free_xz, (newer, newer))

        assert source.path().read_bytes() == PAYLOAD + b"more\r\n"

    def test_leaves_no_partial_file(self, settings):
        _write_xz(settings)

        AgribalyseCsvSource(settings=settings).path()

        assert [p.name for p in settings.paths.cache.iterdir()] == ["AGB32_ecoinvent_free.CSV"]


class TestDescribe:
    def test_describe_names_variant_and_file(self, settings):
        _write_xz(settings)

        assert AgribalyseCsvSource(settings=settings).describe() == {
            "variant": "ecoinvent-free",
            "file": "AGB32_ecoinvent_free.CSV.xz",
            "adapted_recipes": 0,
        }


ADAPTED = "Soybean {BR-GO}| soybean production | Cut-off, U - Adapted from Ecoinvent U"
EXPORT = (
    b"{SimaPro 9.6.0.1}\r\n\r\n"
    b"Process\r\n\r\nProducts\r\nBread {FR}| baking | Cut-off, U;kg;1;100;not defined;Cat;\r\n\r\n"
    b"End\r\n\r\n"
    b"Units\r\nkg;Mass;1;kg\r\n\r\nEnd\r\n"
)


def _write_recipes(settings) -> None:
    recipe = AdaptedRecipe(
        name=ADAPTED,
        identifier="AGB0001",
        category_type="material",
        section="Products",
        product=(ADAPTED, "kg", "1", "100", "not defined", "Cat"),
        source=ActivityIdentity("soybean production", "soybean", "BR-GO"),
        lines=(("Emissions to soil", (("Chlorpyrifos", "agricultural", "kg", "3,0E-5"),)),),
    )
    AdaptedRecipes(recipes=(recipe,)).dump(settings.paths.adapted_processes_json)


class TestAdaptedRecipes:
    def test_recipe_blocks_follow_the_last_process_block(self, settings):
        _write_xz(settings, EXPORT)
        _write_recipes(settings)

        raw = AgribalyseCsvSource(settings=settings).path().read_bytes()

        names = [block.product_name for block in SimaproBlockReader().blocks(raw)]
        assert names == ["Bread {FR}| baking | Cut-off, U", ADAPTED]
        assert raw.endswith(b"Units\r\nkg;Mass;1;kg\r\n\r\nEnd\r\n")
        assert raw.startswith(b"{SimaPro 9.6.0.1}")

    def test_without_recipes_the_file_is_the_archive_as_it_is(self, settings):
        _write_xz(settings, EXPORT)

        assert AgribalyseCsvSource(settings=settings).path().read_bytes() == EXPORT

    def test_newer_recipes_refresh_the_decompressed_copy(self, settings):
        _write_xz(settings, EXPORT)
        source = AgribalyseCsvSource(settings=settings)
        cached = source.path()
        _write_recipes(settings)
        newer = cached.stat().st_mtime + 10
        os.utime(settings.paths.adapted_processes_json, (newer, newer))

        assert ADAPTED.encode("latin-1") in source.path().read_bytes()

    def test_describe_counts_the_recipes(self, settings):
        _write_xz(settings, EXPORT)
        _write_recipes(settings)

        assert AgribalyseCsvSource(settings=settings).describe()["adapted_recipes"] == 1

    def test_the_full_export_gets_no_recipe_block(self, settings):
        settings.paths.agribalyse_csv.write_bytes(EXPORT)
        _write_recipes(settings)
        source = AgribalyseCsvSource(settings=settings)

        assert source.path().read_bytes() == EXPORT
        assert source.describe()["adapted_recipes"] == 0
