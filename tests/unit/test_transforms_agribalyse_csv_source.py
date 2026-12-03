"""``AgribalyseCsvSource`` — full export when present, ecoinvent-free otherwise."""

from __future__ import annotations

import lzma
import os

import pytest

from tests.fixtures.builders import make_settings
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

        assert sorted(p.name for p in settings.paths.cache.iterdir()) == [
            "AGB32_ecoinvent_free.CSV",
            "AGB32_ecoinvent_free.CSV.sha256",
        ]

    def test_refreshes_when_the_archive_changes_although_the_copy_is_newer(self, settings):
        """A copy that keeps times (``cp -p``, ``rsync -a``) can put an older
        modification time on a newer archive."""
        _write_xz(settings)
        source = AgribalyseCsvSource(settings=settings)
        cached = source.path()
        _write_xz(settings, PAYLOAD + b"more\r\n")
        older = cached.stat().st_mtime - 10
        os.utime(settings.paths.agribalyse_csv_ecoinvent_free_xz, (older, older))

        assert source.path().read_bytes() == PAYLOAD + b"more\r\n"


class TestRequest:
    """``Settings.agribalyse_csv`` (``dds-link-all --csv``) picks the variant."""

    def test_ecoinvent_free_is_read_although_the_full_export_is_there(self, settings):
        settings.paths.agribalyse_csv.write_bytes(b"full")
        _write_xz(settings)

        source = AgribalyseCsvSource(settings=settings.with_agribalyse_csv("ecoinvent-free"))

        assert source.variant == "ecoinvent-free"
        assert source.path().read_bytes() == PAYLOAD

    def test_full_asked_for_but_absent_names_the_file(self, settings):
        _write_xz(settings)

        source = AgribalyseCsvSource(settings=settings.with_agribalyse_csv("full"))

        assert source.variant is None
        with pytest.raises(AgribalyseCsvMissingError, match=r"AGB32_final\.CSV"):
            source.path()

    def test_ecoinvent_free_asked_for_but_absent_names_the_file(self, settings):
        settings.paths.agribalyse_csv.write_bytes(b"full")

        source = AgribalyseCsvSource(settings=settings.with_agribalyse_csv("ecoinvent-free"))

        assert source.variant is None
        with pytest.raises(AgribalyseCsvMissingError, match=r"AGB32_ecoinvent_free\.CSV\.xz"):
            source.path()

    def test_an_unknown_request_is_refused(self, settings):
        with pytest.raises(ValueError, match="auto, full, ecoinvent-free"):
            settings.with_agribalyse_csv("free")


class TestLastLinkRequest:
    """A command that asks for no CSV (``Settings.agribalyse_csv is None``: every
    command but ``dds-link-all``) reads what the last link asked for."""

    @staticmethod
    def _both(settings) -> None:
        settings.paths.agribalyse_csv.write_bytes(b"full")
        _write_xz(settings)

    def test_without_a_record_the_full_export_wins(self, settings):
        self._both(settings)

        source = AgribalyseCsvSource(settings=settings)

        assert (source.requested, source.variant, source.follows_last_link) == (
            "auto",
            "full",
            False,
        )

    def test_the_last_links_request_is_followed(self, settings):
        self._both(settings)
        AgribalyseCsvSource(
            settings=settings.with_agribalyse_csv("ecoinvent-free")
        ).record_request()

        source = AgribalyseCsvSource(settings=settings)

        assert (source.requested, source.variant, source.follows_last_link) == (
            "ecoinvent-free",
            "ecoinvent-free",
            True,
        )
        assert source.describe()["follows_last_link"] is True

    def test_a_request_of_its_own_ignores_the_record(self, settings):
        """``dds-link-all`` always asks (``auto`` by default): without ``--csv``
        it reads the full export again, whatever the last link asked for."""
        self._both(settings)
        AgribalyseCsvSource(
            settings=settings.with_agribalyse_csv("ecoinvent-free")
        ).record_request()

        source = AgribalyseCsvSource(settings=settings.with_agribalyse_csv("auto"))

        assert source.variant == "full"
        source.record_request()
        assert AgribalyseCsvSource(settings=settings).variant == "full"

    def test_following_a_request_whose_file_is_gone_says_whose_request_it_was(self, settings):
        _write_xz(settings)
        AgribalyseCsvSource(settings=settings.with_agribalyse_csv("full")).record_request()

        with pytest.raises(AgribalyseCsvMissingError, match=r"last link.*--csv full"):
            AgribalyseCsvSource(settings=settings).path()

    def test_a_record_that_names_no_csv_is_refused(self, settings):
        _write_xz(settings)
        settings.paths.agribalyse_csv_request.write_text("free\n")

        with pytest.raises(
            ValueError, match=r"agribalyse_csv_request\.txt names no Agribalyse CSV"
        ):
            AgribalyseCsvSource(settings=settings).path()


class TestDescribe:
    def test_describe_names_variant_and_file(self, settings):
        _write_xz(settings)

        assert AgribalyseCsvSource(settings=settings).describe() == {
            "requested": "auto",
            "follows_last_link": False,
            "variant": "ecoinvent-free",
            "file": "AGB32_ecoinvent_free.CSV.xz",
            "adapted_recipes": 0,
        }

    def test_describe_says_when_a_variant_was_asked_for(self, settings):
        settings.paths.agribalyse_csv.write_bytes(b"full")
        _write_xz(settings)

        source = AgribalyseCsvSource(settings=settings.with_agribalyse_csv("ecoinvent-free"))

        assert source.describe() == {
            "requested": "ecoinvent-free",
            "follows_last_link": False,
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


class TestStamp:
    """``stamp()`` names every file the parsed text is made from, by content."""

    def test_no_file_no_stamp(self, settings):
        assert AgribalyseCsvSource(settings=settings).stamp() is None

    def test_names_variant_file_size_and_hash(self, settings):
        _write_xz(settings)

        variant, name, size, digest = AgribalyseCsvSource(settings=settings).stamp()

        assert (variant, name) == ("ecoinvent-free", "AGB32_ecoinvent_free.CSV.xz")
        assert size == settings.paths.agribalyse_csv_ecoinvent_free_xz.stat().st_size
        assert len(digest) == 64

    def test_a_recipe_change_changes_the_stamp(self, settings):
        _write_xz(settings, EXPORT)
        source = AgribalyseCsvSource(settings=settings)
        before = source.stamp()

        _write_recipes(settings)

        assert source.stamp() != before

    def test_a_recipe_edit_of_the_same_size_changes_the_stamp(self, settings):
        _write_xz(settings, EXPORT)
        _write_recipes(settings)
        source = AgribalyseCsvSource(settings=settings)
        before = source.stamp()
        recipes = settings.paths.adapted_processes_json
        recipes.write_bytes(recipes.read_bytes().replace(b"3,0E-5", b"4,0E-5"))

        assert source.stamp() != before

    def test_a_moved_modification_time_keeps_the_stamp(self, settings):
        _write_xz(settings, EXPORT)
        _write_recipes(settings)
        source = AgribalyseCsvSource(settings=settings)
        before = source.stamp()
        for path in (
            settings.paths.agribalyse_csv_ecoinvent_free_xz,
            settings.paths.adapted_processes_json,
        ):
            os.utime(path, (1, 1))

        assert source.stamp() == before

    def test_the_full_export_does_not_depend_on_the_recipes(self, settings):
        settings.paths.agribalyse_csv.write_bytes(b"full")
        source = AgribalyseCsvSource(settings=settings)
        before = source.stamp()

        _write_recipes(settings)

        assert before[0] == "full"
        assert source.stamp() == before

    def test_the_stamp_names_the_file_the_run_reads(self, settings):
        settings.paths.agribalyse_csv.write_bytes(b"full")
        _write_xz(settings)

        auto = AgribalyseCsvSource(settings=settings).stamp()
        free = AgribalyseCsvSource(settings=settings.with_agribalyse_csv("ecoinvent-free")).stamp()

        assert auto[:2] == ("full", "AGB32_final.CSV")
        assert free[:2] == ("ecoinvent-free", "AGB32_ecoinvent_free.CSV.xz")

    def test_the_stamp_moves_when_the_full_export_changes(self, settings):
        settings.paths.agribalyse_csv.write_bytes(b"full")
        before = AgribalyseCsvSource(settings=settings).stamp()

        settings.paths.agribalyse_csv.write_bytes(b"a newer full export")

        assert AgribalyseCsvSource(settings=settings).stamp() != before

    def test_the_stamp_moves_when_the_content_changes_at_the_same_size_and_time(self, settings):
        csv = settings.paths.agribalyse_csv
        when = (1_700_000_000_000_000_000, 1_700_000_000_000_000_000)
        csv.write_bytes(b"full export, v1")
        os.utime(csv, ns=when)
        before = AgribalyseCsvSource(settings=settings).stamp()

        csv.write_bytes(b"full export, v2")
        os.utime(csv, ns=when)

        assert AgribalyseCsvSource(settings=settings).stamp() != before

    def test_the_stamp_stays_when_an_unchanged_full_export_is_touched(self, settings):
        """A checkout or a copy moves the time, not the content: no re-parse."""
        csv = settings.paths.agribalyse_csv
        csv.write_bytes(b"full export")
        before = AgribalyseCsvSource(settings=settings).stamp()

        later = csv.stat().st_mtime + 60
        os.utime(csv, (later, later))

        assert AgribalyseCsvSource(settings=settings).stamp() == before


@pytest.mark.parametrize("version", ["3.2", "4.0"])
class TestRequestOfEachRelease:
    """The switch and the record of the last link's request work on the file
    names and the run folder of each release, and one release's record does
    not steer the other."""

    @staticmethod
    def _settings(project_root, version):
        settings = make_settings(
            project_root, agribalyse_version=version, ecoinvent_version=None, biosphere_db_name=None
        )
        settings.paths.source.mkdir(parents=True, exist_ok=True)
        settings.paths.agribalyse_csv.write_bytes(b"full")
        _write_xz(settings)
        return settings

    def test_ecoinvent_free_is_read_although_the_full_export_is_there(self, project_root, version):
        settings = self._settings(project_root, version)

        source = AgribalyseCsvSource(settings=settings.with_agribalyse_csv("ecoinvent-free"))

        assert source.variant == "ecoinvent-free"
        assert source.stamp()[1] == f"{settings.release.csv_stem}_ecoinvent_free.CSV.xz"
        assert source.path() == settings.paths.agribalyse_csv_ecoinvent_free_cache
        assert AgribalyseCsvSource(settings=settings).stamp()[1] == settings.release.full_csv_name

    def test_the_record_belongs_to_the_release_that_linked(self, project_root, version):
        settings = self._settings(project_root, version)
        other = self._settings(project_root, "4.0" if version == "3.2" else "3.2")
        AgribalyseCsvSource(
            settings=settings.with_agribalyse_csv("ecoinvent-free")
        ).record_request()

        assert settings.paths.agribalyse_csv_request.parent == settings.paths.cache
        assert AgribalyseCsvSource(settings=settings).variant == "ecoinvent-free"
        assert AgribalyseCsvSource(settings=other).follows_last_link is False
        assert AgribalyseCsvSource(settings=other).variant == "full"
