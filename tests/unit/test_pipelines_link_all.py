"""Unit tests for ``LinkAllPipeline``.

Covers two contracts:

1. **EF parquet precondition** (Phase L2): the build-time CLIs must have
   produced ``registry/ef_flows.parquet`` and ``registry/method_cfs/_index.json``
   before the linker starts.
2. **Scoring-package emit tail** (Phase L3): the linker terminates by
   calling ``sp.drop_unlinked`` once, projecting ``sp.data`` through
   ``ExchangeFrameBuilder`` + ``Allocator`` + ``ScoringPackageBuilder``,
   writing the package directory under ``cache/scoring_packages/<hash>``,
   emitting ``registry/product_catalog.parquet``, and recording the
   content hash on the run report. ``sp.write_database`` and
   ``MatrixPurger`` MUST NOT be called from this path.
"""

from __future__ import annotations

import importlib
import json

import pandas as pd
import pytest

from pipelines.fast_rescore import FastRescorePipeline
from pipelines.link_all import LinkAllPipeline
from reporting import RunReport
from scoring.activity_location_overrides import ActivityLocationOverrides
from scoring.exchange_frame_builder import ExchangeFrameBuilder
from scoring.method_slug import MethodSlug
from scoring.scoring_package import ScoringPackageBuilder, ScoringPackageStore
from scoring.scoring_package_locator import ScoringPackageLocator
from tests.fixtures.builders import FakeSimaProImporter, make_settings
from transforms.linked_cache import LinkedSpCache
from transforms.sp_csv_parser import ParsedSimaProCsv


class TestLinkAllPipelineEfPrecondition:
    def test_missing_flows_parquet_raises_clear_error(self, settings):
        with pytest.raises(FileNotFoundError, match="EF flows registry"):
            LinkAllPipeline._assert_ef_parquets(settings)

    def test_missing_index_raises_clear_error(self, settings):
        # Provide flows but no method-CFs index.
        flows_path = settings.paths.registry_ef_flows
        flows_path.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(columns=["code", "name", "categories", "unit", "cas"]).to_parquet(
            flows_path, index=False
        )
        with pytest.raises(FileNotFoundError, match="Method-CFs registry index"):
            LinkAllPipeline._assert_ef_parquets(settings)

    def test_returns_row_counts_when_both_present(self, settings):
        flows_path = settings.paths.registry_ef_flows
        flows_path.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(
            [
                {
                    "code": "u1",
                    "name": "n1",
                    "categories": ["air"],
                    "unit": "kg",
                    "cas": None,
                },
                {
                    "code": "u2",
                    "name": "n2",
                    "categories": ["water"],
                    "unit": "kg",
                    "cas": None,
                },
            ]
        ).to_parquet(flows_path, index=False)

        index_path = settings.paths.registry_method_cfs_index
        index_path.parent.mkdir(parents=True, exist_ok=True)
        index_path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "methods": [
                        {"key": ["a", "b"], "slug": "a__b", "n_cfs": 3},
                    ],
                }
            )
        )

        stats = LinkAllPipeline._assert_ef_parquets(settings)
        assert stats == {"ef_flows": 2, "methods": 1}


# ============================================================================
# Phase L3: scoring-package emit tail.


def _seed_empty_ecoinvent_exchanges(settings):
    """Stub the source-side ecoinvent snapshot with an empty parquet.

    ``_emit_scoring_package`` always concatenates the AGB long-form
    rows with ecoinvent's; an empty parquet keeps the schema correct
    while letting the test focus on the AGB-only matrix shape."""
    path = settings.paths.ecoinvent_exchanges_parquet
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "output_database": pd.Series([], dtype="string"),
            "output_code": pd.Series([], dtype="string"),
            "input_database": pd.Series([], dtype="string"),
            "input_code": pd.Series([], dtype="string"),
            "amount": pd.Series([], dtype="float64"),
            "type": pd.Series([], dtype="string"),
        }
    ).to_parquet(path)


_CO2_ROW = ("bio3", "co2", "Carbon dioxide, fossil", ("air",), "kilogram")


def _seed_biosphere_catalog(settings, rows=(_CO2_ROW,)):
    """Biosphere catalog (``database``, ``code``, ``name``, ``categories``,
    ``unit``), by default the fossil CO2 the synthetic process emits; a row's
    unit is cubic metre unless it gives a fifth field. The emit stage reads it
    for the perennial filter, for the characterization audit and for the water
    flows SimaPro's method scores, per unit of row."""
    path = settings.paths.registry_biosphere_catalog
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "database": pd.Series([r[0] for r in rows], dtype="string"),
            "code": pd.Series([r[1] for r in rows], dtype="string"),
            "name": pd.Series([r[2] for r in rows], dtype="string"),
            "categories": pd.Series([list(r[3]) for r in rows], dtype="object"),
            "unit": pd.Series(
                [r[4] if len(r) > 4 else "cubic meter" for r in rows], dtype="string"
            ),
        }
    ).to_parquet(path, index=False)


def _seed_simapro_water_factors(settings):
    """The parsed SimaPro EF 3.1 (adapted) table, ``Water use`` rows only.
    The emit stage scores water use with it and refuses to run without it;
    the export itself is absent here, so its parsed cache is read."""
    path = settings.paths.simapro_ef31_cache
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
            ("Water use", "Raw", "(unspecified)", "Water, river, FR", 6.98, "m3"),
            ("Water use", "Raw", "(unspecified)", "Water, river", 42.95, "m3"),
            ("Water use", "Water", "(unspecified)", "Water", -42.955, "m3"),
        ],
        columns=["simapro_method", "compartment", "sub_compartment", "name", "cf", "flow_unit"],
    ).to_parquet(path, index=False)


def _seed_method_cfs_registry(settings, method_key, rows, *, keep=False):
    """Lay down a single-method registry: ``<dir>/<slug>/cfs.parquet`` + index.
    ``keep`` adds the method to those already there."""
    out_dir = settings.paths.registry_method_cfs_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = MethodSlug.encode(method_key)
    method_dir = out_dir / slug
    method_dir.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows, columns=["database", "code", "amount"]).astype(
        {"database": "string", "code": "string"}
    )
    df.to_parquet(method_dir / "cfs.parquet", index=False)
    index_path = settings.paths.registry_method_cfs_index
    others = json.loads(index_path.read_text())["methods"] if keep else []
    index_path.write_text(
        json.dumps(
            {
                "version": 1,
                "methods": [
                    *others,
                    {"key": list(method_key), "slug": slug, "n_cfs": len(rows)},
                ],
            },
            sort_keys=True,
            indent=2,
        )
    )


def _trivial_sp_data():
    """Two activities, one shared product, one biosphere flow with a CF.

    Activity 'a' produces product (agb, p1) and emits 1 kg CO2.
    Activity 'b' produces product (agb, p2) and consumes (agb, p1).
    The technosphere is square (2 products × 2 activities) without
    needing the allocator to split anything.
    """
    return [
        {
            "database": "agb",
            "code": "a",
            "name": "wheat",
            "type": "process",
            "unit": "kg",
            "exchanges": [
                {"type": "production", "input": ("agb", "p1"), "amount": 1.0},
                {"type": "biosphere", "input": ("bio3", "co2"), "amount": 1.0},
            ],
        },
        {
            "database": "agb",
            "code": "b",
            "name": "bread",
            "type": "process",
            "unit": "kg",
            "exchanges": [
                {"type": "production", "input": ("agb", "p2"), "amount": 1.0},
                {"type": "technosphere", "input": ("agb", "p1"), "amount": 0.4},
                # An unlinked exchange — must be stripped by drop_unlinked
                # before reaching the matrix builders.
                {"type": "technosphere", "amount": 0.1},
            ],
        },
    ]


class TestEmitScoringPackage:
    """Tests on ``LinkAllPipeline._emit_scoring_package`` — exercises the
    whole tail without booting Brightway / SimaPro."""

    METHOD_KEY = ("ef", "v3.1", "climate change", "GWP100")
    CO2_FACTOR = ({"database": "bio3", "code": "co2", "amount": 1.0},)
    NO_CO2_FACTOR = ({"database": "bio3", "code": "unused", "amount": 1.0},)

    def _seed(self, settings, rows):
        _seed_method_cfs_registry(settings, self.METHOD_KEY, rows=list(rows))
        _seed_empty_ecoinvent_exchanges(settings)
        _seed_biosphere_catalog(settings)
        _seed_simapro_water_factors(settings)

    def test_failed_audit_writes_its_own_receipt_and_emits_no_package(self, settings):
        self._seed(settings, self.NO_CO2_FACTOR)
        sp = FakeSimaProImporter(_trivial_sp_data())
        with pytest.raises(ValueError, match="Characterization audit failed"):
            LinkAllPipeline._emit_scoring_package(sp, settings, RunReport())
        receipt = json.loads(settings.paths.dashboard_characterization_audit.read_text())
        assert receipt["status"] == "failed"
        assert receipt["methods"][0]["missing_core_gases"][0]["code"] == "co2"
        assert len(receipt["candidate_content_hash"]) == 64
        assert not settings.paths.dashboard_run_report.exists()
        assert not list(settings.paths.scoring_packages_root.glob("*/technosphere.csr.npz"))

    @pytest.mark.parametrize(
        ("version", "ecoinvent"), [("3.2", "3.9.1"), ("4.0", "3.11")], ids=["3.2", "4.0"]
    )
    def test_each_release_audits_its_candidate_in_its_own_run_folder(
        self, project_root, version, ecoinvent
    ):
        settings = make_settings(
            project_root,
            agribalyse_version=version,
            ecoinvent_version=ecoinvent,
            biosphere_db_name=f"ecoinvent-{ecoinvent}-biosphere",
        )
        receipt_path = project_root / "dashboard" / version / "characterization_audit.json"
        assert settings.paths.dashboard_characterization_audit == receipt_path

        self._seed(settings, self.CO2_FACTOR)
        payload = LinkAllPipeline._emit_scoring_package(
            FakeSimaProImporter(_trivial_sp_data()), settings, RunReport()
        )
        receipt = json.loads(receipt_path.read_text())
        assert receipt["status"] == "passed"
        assert receipt["candidate_content_hash"] == payload["content_hash"]
        assert receipt["methods"][0]["core_gas_flows_checked"] == 1

        self._seed(settings, self.NO_CO2_FACTOR)
        with pytest.raises(ValueError, match="Characterization audit failed"):
            LinkAllPipeline._emit_scoring_package(
                FakeSimaProImporter(_trivial_sp_data()), settings, RunReport()
            )
        assert json.loads(receipt_path.read_text())["status"] == "failed"
        packages = list(settings.paths.scoring_packages_root.glob("*/technosphere.csr.npz"))
        assert [p.parent.name for p in packages] == [payload["content_hash"]]
        other = "4.0" if version == "3.2" else "3.2"
        assert not (project_root / "dashboard" / other / receipt_path.name).exists()

    def test_failed_audit_keeps_the_pointer_to_the_last_emitted_package(self, settings):
        # A full link run passes and records its package, as LinkAllPipeline.run() does.
        self._seed(settings, self.CO2_FACTOR)
        report = RunReport()
        payload = LinkAllPipeline._emit_scoring_package(
            FakeSimaProImporter(_trivial_sp_data()), settings, report
        )
        report.add_stage("scoring_package", payload)
        report.write(settings.paths.dashboard_run_report)
        last_good = settings.paths.dashboard_run_report.read_bytes()
        assert report.stages["characterization_audit"]["status"] == "passed"
        receipt = json.loads(settings.paths.dashboard_characterization_audit.read_text())
        assert receipt["status"] == "passed"
        assert receipt["candidate_content_hash"] == payload["content_hash"]

        # The registry loses the CO2 factor; the next full run starts a fresh report.
        self._seed(settings, self.NO_CO2_FACTOR)
        with pytest.raises(ValueError, match="Characterization audit failed"):
            LinkAllPipeline._emit_scoring_package(
                FakeSimaProImporter(_trivial_sp_data()), settings, RunReport()
            )

        assert settings.paths.dashboard_run_report.read_bytes() == last_good
        locator = ScoringPackageLocator(settings=settings)
        assert locator.content_hash() == payload["content_hash"]
        assert locator.load().content_hash == payload["content_hash"]
        receipt = json.loads(settings.paths.dashboard_characterization_audit.read_text())
        assert receipt["status"] == "failed"
        assert receipt["candidate_content_hash"] != payload["content_hash"]

    def test_an_audit_that_raises_writes_no_receipt_and_keeps_the_last_one(self, settings):
        self._seed(settings, self.CO2_FACTOR)
        report = RunReport()
        payload = LinkAllPipeline._emit_scoring_package(
            FakeSimaProImporter(_trivial_sp_data()), settings, report
        )
        report.add_stage("scoring_package", payload)
        report.write(settings.paths.dashboard_run_report)
        last_receipt = settings.paths.dashboard_characterization_audit.read_bytes()
        last_report = settings.paths.dashboard_run_report.read_bytes()

        # Two factor rows for one flow: the audit cannot be made, it raises.
        self._seed(settings, self.CO2_FACTOR + self.CO2_FACTOR)
        with pytest.raises(ValueError, match="Duplicate characterization flow ids"):
            LinkAllPipeline._emit_scoring_package(
                FakeSimaProImporter(_trivial_sp_data()), settings, RunReport()
            )

        assert settings.paths.dashboard_characterization_audit.read_bytes() == last_receipt
        assert settings.paths.dashboard_run_report.read_bytes() == last_report
        assert not list(settings.paths.dashboard.glob("*.partial"))

    @pytest.mark.parametrize(
        ("method", "flow_name", "reason"),
        [
            (
                ("ef", "v3.1", "acidification", "AE"),
                "Carbon dioxide, fossil",
                "no headline climate",
            ),
            (METHOD_KEY, "Ammonia", "no emitted flow was recognised as a core gas"),
        ],
    )
    def test_unaudited_candidate_writes_its_reason_and_emits_no_package(
        self, settings, method, flow_name, reason
    ):
        _seed_method_cfs_registry(settings, method, rows=list(self.CO2_FACTOR))
        _seed_empty_ecoinvent_exchanges(settings)
        _seed_biosphere_catalog(settings, rows=[("bio3", "co2", flow_name, ("air",), "kilogram")])
        _seed_simapro_water_factors(settings)
        with pytest.raises(ValueError, match=reason):
            LinkAllPipeline.emit_scoring_package(
                FakeSimaProImporter(_trivial_sp_data()), settings, RunReport()
            )
        receipt = json.loads(settings.paths.dashboard_characterization_audit.read_text())
        assert receipt["status"] == "not_audited"
        assert reason in receipt["not_audited_reason"]
        assert not (
            settings.paths.scoring_packages_root / receipt["candidate_content_hash"]
        ).exists()
        assert not settings.paths.dashboard_run_report.exists()

    @pytest.mark.parametrize(
        ("method", "status"),
        [(METHOD_KEY, "failed"), (("ef", "v3.1", "acidification", "AE"), "not_audited")],
    )
    def test_unsuccessful_audit_in_a_fast_rescore_keeps_the_last_run_report(
        self, settings, method, status
    ):
        settings.paths.agribalyse_csv.parent.mkdir(parents=True, exist_ok=True)
        settings.paths.agribalyse_csv.write_text("stand-in for the SimaPro export")
        LinkedSpCache(settings=settings).write(
            ParsedSimaProCsv(db_name="agb", data=_trivial_sp_data(), parameters=[])
        )
        self._seed(settings, self.CO2_FACTOR)
        passed = FastRescorePipeline(settings=settings).run()
        last_good = settings.paths.dashboard_run_report.read_bytes()

        _seed_method_cfs_registry(settings, method, rows=list(self.NO_CO2_FACTOR))
        with pytest.raises(ValueError, match="Characterization audit"):
            FastRescorePipeline(settings=settings).run()

        assert settings.paths.dashboard_run_report.read_bytes() == last_good
        assert (
            ScoringPackageLocator(settings=settings).content_hash()
            == passed.stages["scoring_package"]["content_hash"]
        )
        receipt = json.loads(settings.paths.dashboard_characterization_audit.read_text())
        assert receipt["status"] == status
        assert not (
            settings.paths.scoring_packages_root / receipt["candidate_content_hash"]
        ).exists()

    def test_writes_scoring_package_and_records_content_hash(self, settings):
        method_key = ("ef", "v3.1", "climate change", "GWP100")
        co2_id = ExchangeFrameBuilder.flow_id_for(("bio3", "co2"))
        _seed_method_cfs_registry(
            settings,
            method_key,
            rows=[{"database": "bio3", "code": "co2", "amount": 1.0}],
        )

        _seed_empty_ecoinvent_exchanges(settings)
        _seed_biosphere_catalog(settings)
        _seed_simapro_water_factors(settings)
        sp = FakeSimaProImporter(_trivial_sp_data())
        report = RunReport()

        payload = LinkAllPipeline._emit_scoring_package(sp, settings, report)

        # drop_unlinked called exactly once with the reckless flag.
        assert sp.drop_unlinked_calls == 1
        # write_database NOT called — would have raised AssertionError.
        assert sp.write_database_calls == 0

        # Stage payload carries the package metadata.
        assert "content_hash" in payload and len(payload["content_hash"]) == 64
        assert payload["n_products"] == 2
        assert payload["n_activities"] == 2
        assert payload["n_methods"] == 1
        # exchanges_dropped reflects the unlinked technosphere row.
        assert payload["exchanges_dropped"] == 1

        # Run-report matrix shape matches the package.
        assert report.matrix_shape == {
            "rows": 2,
            "cols": 2,
            "deficit": 0,
            "square": True,
        }

        # Package directory exists and is keyed by the content hash.
        package_root = settings.paths.scoring_packages_root
        package_dir = package_root / payload["content_hash"]
        assert package_dir.is_dir()
        assert (package_dir / "technosphere.csr.npz").exists()
        assert (package_dir / "biosphere.csr.npz").exists()
        assert (package_dir / "ids.json").exists()

        # The CO2 CF was projected to (flow_id, cf) — flow_id matches
        # ``ExchangeFrameBuilder.flow_id_for`` for the same key.
        ids = json.loads((package_dir / "ids.json").read_text())
        assert str(co2_id) in ids["biosphere_row_id_to_idx"]

    def test_writes_product_catalog_parquet(self, settings):
        method_key = ("ef", "v3.1", "climate change", "GWP100")
        _seed_method_cfs_registry(
            settings,
            method_key,
            rows=[{"database": "bio3", "code": "co2", "amount": 1.0}],
        )

        _seed_empty_ecoinvent_exchanges(settings)
        _seed_biosphere_catalog(settings)
        _seed_simapro_water_factors(settings)
        sp = FakeSimaProImporter(_trivial_sp_data())
        LinkAllPipeline._emit_scoring_package(sp, settings, RunReport())

        catalog = pd.read_parquet(settings.paths.registry_product_catalog)
        # One row per activity in sp.data, sorted by (database, code).
        assert list(zip(catalog["database"], catalog["code"], strict=False)) == [
            ("agb", "a"),
            ("agb", "b"),
        ]
        # product_id resolves the activity's *production input* — the
        # actual product node, not the activity's own (db, code). For
        # ``_trivial_sp_data`` activity 'a' produces ('agb', 'p1') and
        # activity 'b' produces ('agb', 'p2').
        expected_products = {"a": ("agb", "p1"), "b": ("agb", "p2")}
        for _, row in catalog.iterrows():
            expected = ExchangeFrameBuilder.flow_id_for(expected_products[row["code"]])
            assert int(row["product_id"]) == expected
        # Schema columns present.
        assert set(catalog.columns) >= {
            "database",
            "code",
            "name",
            "type",
            "unit",
            "product_id",
        }

    def test_writes_the_recipe_of_rebuilt_processes_beside_the_package(self, settings):
        """A process rebuilt from ecoinvent tags each exchange with its
        ecoinvent source; the emit stage collects the tagged exchanges that
        reach the package into ``rebuilt_recipe.parquet`` beside it, so a
        skeleton can carry the recipe instead of the amounts."""
        from scoring.rebuilt_recipe import RebuiltRecipe

        method_key = ("ef", "v3.1", "climate change", "GWP100")
        _seed_method_cfs_registry(
            settings,
            method_key,
            rows=[{"database": "bio3", "code": "co2", "amount": 1.0}],
        )
        _seed_empty_ecoinvent_exchanges(settings)
        _seed_biosphere_catalog(settings)
        _seed_simapro_water_factors(settings)
        source = {
            "output_code": "ei-wheat",
            "input_database": "ecoinvent-biosphere",
            "input_code": "co2",
            "type": "biosphere",
            "multiplier": 1.0,
        }
        data = _trivial_sp_data()
        data[0]["exchanges"][1][RebuiltRecipe.ATTRIBUTE] = source

        payload = LinkAllPipeline._emit_scoring_package(
            FakeSimaProImporter(data), settings, RunReport()
        )

        package_dir = settings.paths.scoring_packages_root / payload["content_hash"]
        recipe = RebuiltRecipe.read(package_dir)
        assert recipe is not None
        rows = recipe.frame
        assert len(rows) == 1
        row = rows.iloc[0]
        assert row["output_id"] == ExchangeFrameBuilder.flow_id_for(("agb", "a"))
        assert row["input_id"] == ExchangeFrameBuilder.flow_id_for(("bio3", "co2"))
        assert (row["matrix"], row["sign"], row["source_output_code"]) == (
            "biosphere",
            1.0,
            "ei-wheat",
        )

    def test_does_not_import_matrix_purger(self, settings, monkeypatch):
        # MatrixPurger has been deleted — but if any future refactor
        # accidentally re-introduces it, this guard fails fast.
        method_key = ("ef", "v3.1", "climate change", "GWP100")
        _seed_method_cfs_registry(
            settings,
            method_key,
            rows=[{"database": "bio3", "code": "co2", "amount": 1.0}],
        )

        _seed_empty_ecoinvent_exchanges(settings)
        _seed_biosphere_catalog(settings)
        _seed_simapro_water_factors(settings)
        sp = FakeSimaProImporter(_trivial_sp_data())
        # If anything tries to import ``reporting.matrix_purger`` the
        # import error surfaces here.
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module("reporting.matrix_purger")

        payload = LinkAllPipeline._emit_scoring_package(sp, settings, RunReport())
        assert payload, "Scoring-package payload must be non-empty"
        assert "content_hash" in payload


class TestEmitScoresWaterUseLikeSimaPro:
    """The emit stage scores water use per exchange with SimaPro's factors:
    an AGRIBALYSE exchange by the SimaPro name it carried in the CSV
    (``Water, river, FR``), water to air not at all."""

    @pytest.mark.parametrize("database", ["ecoinvent-3.9.1", "ecoinvent-3.11"])
    def test_water_use_score_is_simapros(self, settings, database):
        # 4.0 keys its methods ``ecoinvent-3.11``, 3.2 ``ecoinvent-3.9.1``.
        method_key = (database, *ScoringPackageBuilder.WATER_USE_METHOD[1:])
        # The characterization audit needs a climate method and fossil CO2.
        _seed_method_cfs_registry(
            settings,
            ("ef", "v3.1", "climate change", "GWP100"),
            rows=[{"database": "bio3", "code": "co2", "amount": 1.0}],
        )
        # The flow-level factors characterise evaporation; SimaPro does not.
        _seed_method_cfs_registry(
            settings,
            method_key,
            rows=[{"database": "bio3", "code": "evap", "amount": 42.95}],
            keep=True,
        )
        _seed_empty_ecoinvent_exchanges(settings)
        _seed_biosphere_catalog(
            settings,
            rows=[
                _CO2_ROW,
                ("bio3", "river", "Water, river", ("natural resource", "in water")),
                ("bio3", "evap", "Water", ("air",)),
            ],
        )
        _seed_simapro_water_factors(settings)
        data = _trivial_sp_data()
        data[0]["exchanges"] += [
            {
                "type": "biosphere",
                "input": ("bio3", "river"),
                "amount": 2.0,
                "unit": "cubic meter",
                "name": "Water, river",
                "_regional_source_name": "Water, river, FR",
                "context": ["natural resource", "in water"],
            },
            {
                "type": "biosphere",
                "input": ("bio3", "evap"),
                "amount": 1.0,
                "name": "Water",
                "_regional_source_name": "Water",
                "context": ["air"],
            },
        ]
        report = RunReport()

        payload = LinkAllPipeline._emit_scoring_package(FakeSimaProImporter(data), settings, report)

        pkg = ScoringPackageStore(root=settings.paths.scoring_packages_root).read(
            payload["content_hash"]
        )
        col = pkg.technosphere.col_id_to_idx[ExchangeFrameBuilder.flow_id_for(("agb", "a"))]
        q_at_b = (pkg.methods[method_key] @ pkg.biosphere.matrix).toarray()[0]
        score = q_at_b + pkg.corrections[method_key].toarray()[0]
        assert score[col] == pytest.approx(2.0 * 6.98)
        assert q_at_b[col] == pytest.approx(42.95)
        assert report.stages["water_use_simapro"]["exchange_factors"] == 1
        assert report.stages["water_use_simapro"]["unlisted_exchanges"] == 0
        # How each scored entry of B was resolved: the river withdrawal by its
        # SimaPro name, evaporation (characterised only by q) not at all.
        assert report.stages["water_use_simapro"]["entries"] == {
            "exchange_name": 1,
            "not_characterised": 1,
        }


class TestColIdToLocationOverrides:
    """``_col_id_to_location`` must honour the curated per-activity overrides.

    The default resolver leaves GLO/RoW/RER at None (global CF fallback),
    which over-counts evaporation on FR-greenhouse AGB stand-ins. The
    override table is the escape hatch — exhaustively tested here so a
    later refactor can't silently drop the override pass and let sweet
    pepper drift back to 4.8× ADEME.
    """

    @staticmethod
    def _sp_dataset(name: str, db: str = "agribalyse-3.2", code: str = "X"):
        return {"name": name, "database": db, "code": code, "location": None}

    def test_override_promotes_glo_to_iso_country(self, tmp_path):
        sp_data = [self._sp_dataset("bell pepper production, in heated greenhouse GLO")]
        key = ExchangeFrameBuilder.flow_id_for(("agribalyse-3.2", "X"))

        # Without override → GLO collapses to AGGREGATE_FALLBACK (None);
        # the entry is dropped from the map and the global CF is used.
        baseline = LinkAllPipeline._col_id_to_location(
            pd.DataFrame(columns=["database", "code", "location"]),
            sp_data,
            overrides=ActivityLocationOverrides.empty(),
        )
        assert key not in baseline

        # With override → the activity is mapped to FR despite the GLO
        # name suffix, so the regional correction will fire for it.
        overrides_path = self._write_overrides(
            tmp_path / "ov.json",
            [{"database": "agribalyse-3.2", "code": "X", "location": "FR"}],
        )
        with_override = LinkAllPipeline._col_id_to_location(
            pd.DataFrame(columns=["database", "code", "location"]),
            sp_data,
            overrides=ActivityLocationOverrides.load(overrides_path),
        )
        assert with_override[key] == "FR"

    def test_override_wins_over_ecoinvent_catalog_location(self, tmp_path):
        """Catalog says BR; override pins FR — override wins."""
        ei = pd.DataFrame(
            {"database": ["ecoinvent-3.9.1-cutoff"], "code": ["abc"], "location": ["BR"]}
        )
        overrides_path = tmp_path / "ov.json"
        self._write_overrides(
            overrides_path,
            [{"database": "ecoinvent-3.9.1-cutoff", "code": "abc", "location": "FR"}],
        )
        out = LinkAllPipeline._col_id_to_location(
            ei, sp_data=None, overrides=ActivityLocationOverrides.load(overrides_path)
        )
        key = ExchangeFrameBuilder.flow_id_for(("ecoinvent-3.9.1-cutoff", "abc"))
        assert out[key] == "FR"

    def test_no_override_kwarg_is_backwards_compatible(self):
        # Older call sites pre-fix don't pass ``overrides=``. The default
        # behavior must match the historic resolver: aggregate fallback
        # logic applies, no overrides forced.
        sp_data = [self._sp_dataset("activity name FR", code="Y")]
        out = LinkAllPipeline._col_id_to_location(
            pd.DataFrame(columns=["database", "code", "location"]), sp_data
        )
        key = ExchangeFrameBuilder.flow_id_for(("agribalyse-3.2", "Y"))
        assert out[key] == "FR"

    def test_an_allocator_split_takes_its_parent_location(self):
        # The Allocator mints split ids that are no (database, code) hash; the
        # split is its parent's process for one product, so it is where the
        # parent is. Without this, the regional correction misses every split.
        sp_data = [self._sp_dataset("olive oil and pomace production FR", code="P")]
        parent = ExchangeFrameBuilder.flow_id_for(("agribalyse-3.2", "P"))
        out = LinkAllPipeline._col_id_to_location(
            pd.DataFrame(columns=["database", "code", "location"]),
            sp_data,
            synthetic_provenance={-11: (parent, 101), -12: (parent, 102)},
        )
        assert out[-11] == "FR"
        assert out[-12] == "FR"

    def test_a_split_follows_an_override_of_its_parent(self, tmp_path):
        sp_data = [self._sp_dataset("tomato and leaves production GLO", code="P")]
        parent = ExchangeFrameBuilder.flow_id_for(("agribalyse-3.2", "P"))
        overrides_path = self._write_overrides(
            tmp_path / "ov.json",
            [{"database": "agribalyse-3.2", "code": "P", "location": "FR"}],
        )
        out = LinkAllPipeline._col_id_to_location(
            pd.DataFrame(columns=["database", "code", "location"]),
            sp_data,
            overrides=ActivityLocationOverrides.load(overrides_path),
            synthetic_provenance={-11: (parent, 101)},
        )
        assert out[-11] == "FR"

    # An unnamed multi-output block: the reader names the parent
    # ``MFP: <product>⧺<product>`` with each name cut at 25 characters, so the
    # parent's name has lost the ``{FR}`` its child's full name still carries.
    _MFP_PARENT = "MFP: Albacore tuna, main produ⧺Fresh albacore tuna, Fish"
    _MFP_CHILD = "Fresh albacore tuna, Fish by products {FR} (read-only process)"

    @classmethod
    def _child(cls, name: str, parent_code: str, product_code: str, code: str = "C"):
        return {
            **cls._sp_dataset(name, code=code),
            "type": "readonly_process",
            "mf_parent_key": ("agribalyse-3.2", parent_code),
            "exchanges": [
                {
                    "type": "production",
                    "functional": True,
                    "input": ("agribalyse-3.2", product_code),
                },
                {"type": "production", "functional": False, "input": None},
            ],
        }

    def _allocated(self, parent_name, child_name, overrides=None):
        """Locations of the parent, the reader's child and the Allocator's
        split of one product (split id -11), plus a split of a second
        product the reader wrote no child for (split id -12)."""
        sp_data = [
            self._sp_dataset(parent_name, code="P"),
            self._child(child_name, parent_code="P", product_code="PR1"),
        ]
        fid = ExchangeFrameBuilder.flow_id_for
        parent, child = fid(("agribalyse-3.2", "P")), fid(("agribalyse-3.2", "C"))
        product, other = fid(("agribalyse-3.2", "PR1")), fid(("agribalyse-3.2", "PR2"))
        out = LinkAllPipeline._col_id_to_location(
            pd.DataFrame(columns=["database", "code", "location"]),
            sp_data,
            overrides=overrides,
            synthetic_provenance={-11: (parent, product), -12: (parent, other)},
        )
        return out.get(parent), out.get(child), out.get(-11), out.get(-12)

    def test_a_split_takes_the_location_of_the_readers_child(self):
        parent, child, split, other = self._allocated(self._MFP_PARENT, self._MFP_CHILD)
        assert parent is None
        assert child == split == "FR"
        assert other is None  # no child for that product: the parent's (none)

    def test_an_override_of_the_parent_reaches_the_child_and_the_split(self, tmp_path):
        overrides = ActivityLocationOverrides.load(
            self._write_overrides(
                tmp_path / "ov.json",
                [{"database": "agribalyse-3.2", "code": "P", "location": "ES"}],
            )
        )
        parent, child, split, other = self._allocated(
            self._MFP_PARENT, self._MFP_CHILD, overrides=overrides
        )
        assert parent == child == split == other == "ES"

    def test_an_override_of_the_child_wins_for_the_split_too(self, tmp_path):
        overrides = ActivityLocationOverrides.load(
            self._write_overrides(
                tmp_path / "ov.json",
                [
                    {"database": "agribalyse-3.2", "code": "P", "location": "ES"},
                    {"database": "agribalyse-3.2", "code": "C", "location": "IT"},
                ],
            )
        )
        parent, child, split, other = self._allocated(
            self._MFP_PARENT, self._MFP_CHILD, overrides=overrides
        )
        assert (parent, child, split, other) == ("ES", "IT", "IT", "ES")

    def test_a_child_without_location_takes_its_parents(self):
        parent, child, split, _ = self._allocated(
            "olive oil and pomace production FR", "Olive pomace (read-only process)"
        )
        assert parent == child == split == "FR"

    def test_a_split_of_a_parent_without_location_has_none(self):
        sp_data = [self._sp_dataset("tomato and leaves production GLO", code="P")]
        parent = ExchangeFrameBuilder.flow_id_for(("agribalyse-3.2", "P"))
        out = LinkAllPipeline._col_id_to_location(
            pd.DataFrame(columns=["database", "code", "location"]),
            sp_data,
            synthetic_provenance={-11: (parent, 101)},
        )
        assert parent not in out
        assert -11 not in out

    @staticmethod
    def _write_overrides(path, rows: list[dict]) -> pathlib.Path:  # noqa: F821 - typing-only string
        path.write_text(json.dumps({"version": 1, "overrides": rows}))
        return path


def test_project_method_cfs_empty():
    empty = pd.DataFrame(
        {
            "database": pd.Series([], dtype="string"),
            "code": pd.Series([], dtype="string"),
            "amount": pd.Series([], dtype="float64"),
        }
    )
    result = LinkAllPipeline._project_method_cfs(empty)
    assert list(result.columns) == ["flow_id", "cf"]
    assert len(result) == 0
    assert result["flow_id"].dtype == "int64"
    assert result["cf"].dtype == "float64"
