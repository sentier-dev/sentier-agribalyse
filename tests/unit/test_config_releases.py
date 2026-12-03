"""``AgribalyseRelease`` and the way settings and paths follow it."""

from __future__ import annotations

import pytest

from cli.reset import ResetCli
from config import AgribalyseRelease, Paths, Settings


class TestRelease:
    def test_known_versions(self):
        assert AgribalyseRelease.versions() == ("3.2", "4.0")

    def test_unknown_version_names_the_supported_ones(self):
        with pytest.raises(ValueError, match=r"Known versions: 3\.2, 4\.0"):
            AgribalyseRelease.of("5.0")

    def test_default_is_the_latest(self, monkeypatch):
        monkeypatch.delenv(AgribalyseRelease.ENV_VAR, raising=False)

        assert AgribalyseRelease.default_version() == "4.0"
        assert Settings().agribalyse_version == "4.0"

    def test_environment_variable_selects_the_version(self, monkeypatch):
        monkeypatch.setenv(AgribalyseRelease.ENV_VAR, "3.2")

        settings = Settings()

        assert settings.agribalyse_version == "3.2"
        assert settings.paths.agribalyse_version == "3.2"

    @pytest.mark.parametrize(
        ("version", "ecoinvent", "form", "loops", "canonical", "project"),
        [
            ("3.2", "3.9.1", "resolver", "per_row", False, "agribalyse-ef31"),
            ("4.0", "3.11", "decomposition", "netted_pair", True, "agribalyse-4.0-ef31"),
        ],
    )
    def test_each_release_keeps_the_behaviour_it_was_checked_with(
        self, version, ecoinvent, form, loops, canonical, project
    ):
        release = AgribalyseRelease.of(version)

        assert release.ecoinvent_version == ecoinvent
        assert release.simapro_form_matching == form
        assert release.self_loop_rule == loops
        assert release.canonical_biosphere_db is canonical
        assert release.bw_project_name == project


class TestPathsFollowTheRelease:
    @pytest.mark.parametrize(
        ("version", "csv", "archive", "flowmap", "snapshot"),
        [
            (
                "3.2",
                "AGB32_final.CSV",
                "AGB32_ecoinvent_free.CSV.xz",
                "agribalyse-3.2-ecoinvent-3.10-biosphere.json",
                "ecoinvent-3.9.1-cutoff-exchanges.parquet",
            ),
            (
                "4.0",
                "AGB40_WO_EI.CSV",
                "AGB40_ecoinvent_free.CSV.xz",
                "agribalyse-4.0-ecoinvent-biosphere.json",
                "ecoinvent-3.11-cutoff-exchanges.parquet",
            ),
        ],
    )
    def test_source_files(self, tmp_path, version, csv, archive, flowmap, snapshot):
        paths = Paths(package_root=tmp_path, agribalyse_version=version)

        assert paths.agribalyse_csv.name == csv
        assert paths.agribalyse_csv_ecoinvent_free_xz.name == archive
        assert paths.biosphere_flowmap_json.name == flowmap
        assert paths.ecoinvent_exchanges_parquet.name == snapshot
        assert paths.adapted_processes_json.name == f"agribalyse-{version}-adapted-processes.json"

    def test_two_releases_never_share_a_run_directory(self, tmp_path):
        old = Paths(package_root=tmp_path, agribalyse_version="3.2")
        new = Paths(package_root=tmp_path, agribalyse_version="4.0")

        for name in ("cache", "registry", "dashboard", "to_review", "unlinked", "bw_package"):
            assert getattr(old, name) == tmp_path / name / "3.2"
            assert getattr(new, name) == tmp_path / name / "4.0"
        assert old.source == new.source

    def test_shipped_files_exist_for_every_release(self):
        for version in AgribalyseRelease.versions():
            paths = Paths(agribalyse_version=version)

            assert paths.agribalyse_csv_ecoinvent_free_xz.exists(), version
            assert paths.stripped_processes_json.exists(), version
            assert paths.adapted_processes_json.exists(), version
            assert paths.copied_unit_processes_json.exists(), version
            assert paths.biosphere_flowmap_json.exists(), version
            assert (paths.dashboard / "backtest_dashboard.html").exists(), version


class TestSettingsKeepPathsInStep:
    def test_paths_take_the_version_of_the_settings(self, tmp_path):
        settings = Settings(agribalyse_version="3.2", paths=Paths(package_root=tmp_path))

        assert settings.paths.package_root == tmp_path
        assert settings.paths.agribalyse_version == "3.2"
        assert settings.paths.resolved_ecoinvent_version == "3.9.1"

    def test_an_ecoinvent_override_reaches_the_snapshot_names(self, tmp_path):
        settings = Settings(
            agribalyse_version="4.0", ecoinvent_version="3.12", paths=Paths(package_root=tmp_path)
        )

        assert settings.paths.ecoinvent_activities_json.name == (
            "ecoinvent-3.12-cutoff-activities.json"
        )

    def test_with_agribalyse_switches_everything(self, tmp_path):
        settings = Settings(agribalyse_version="3.2", paths=Paths(package_root=tmp_path))

        switched = settings.with_agribalyse("4.0")

        assert switched.resolved_ecoinvent_version == "3.11"
        assert switched.paths.registry == tmp_path / "registry" / "4.0"
        assert switched.release.bw_project_name == "agribalyse-4.0-ef31"


class TestCliFlag:
    def test_every_cli_takes_the_version(self):
        args = ResetCli.parser().parse_args(["--agribalyse-version", "3.2"])

        assert args.agribalyse_version == "3.2"

    def test_unknown_version_is_refused_by_the_parser(self):
        with pytest.raises(SystemExit):
            ResetCli.parser().parse_args(["--agribalyse-version", "5.0"])
