"""Filesystem layout. Frozen dataclass — single instance passed everywhere.

Layout::

    source/                authoritative inputs + the randonneur packages we publish
    cache/<version>/       derived parquet/pickle caches (gitignored)
    registry/<version>/    built MappingRegistry parquets (one per concern)
    dashboard/<version>/   run reports, audit logs, the dashboard and its data
    to_review/<version>/   human-review artifacts
    unlinked/<version>/    residual unlinked exports
    bw_package/<version>/  Brightway export (``dds-build-bw-package``)

``<version>`` is the Agribalyse release (``3.2``, ``4.0``): the runs of two
releases never share a directory, so one checkout holds both. ``source/``
is shared; release-specific files carry the version in their name.

REFACTOR_FINAL F6 removed ``.bw_projects/`` — the runtime is bw2data-free
and never bootstraps a Brightway project. There is no legacy ``inputs/``
(renamed to ``source/``) and no ``outputs/``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from config.releases import AgribalyseRelease

# src/config/paths.py → src/config → src → repo root
_REPO_ROOT: Path = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Paths:
    """All filesystem locations the pipeline reads or writes."""

    package_root: Path = field(default_factory=lambda: _REPO_ROOT)

    agribalyse_version: str = field(default_factory=AgribalyseRelease.default_version)
    """Selects the release-specific source files and the run directories.
    ``Settings`` keeps it equal to its own ``agribalyse_version``."""

    ecoinvent_version: str | None = None
    """Names the gitignored ecoinvent snapshot files under ``source/``.
    ``None``: the ecoinvent version the Agribalyse release was built on."""

    @property
    def release(self) -> AgribalyseRelease:
        return AgribalyseRelease.of(self.agribalyse_version)

    @property
    def resolved_ecoinvent_version(self) -> str:
        return self.ecoinvent_version or self.release.ecoinvent_version

    def _release_file(self, suffix: str) -> str:
        """``agribalyse-<version>-<suffix>``: a source file kept per release."""
        return f"agribalyse-{self.agribalyse_version}-{suffix}"

    # --- Top-level directories --------------------------------------------

    @property
    def source(self) -> Path:
        return self.package_root / "source"

    @property
    def randonneur_packages(self) -> Path:
        return self.source / "randonneur_packages"

    @property
    def bw2io_data(self) -> Path:
        """Static reference data lifted from bw2io (migration JSON files)."""
        return self.source / "bw2io-data"

    @property
    def cache(self) -> Path:
        return self.package_root / "cache" / self.agribalyse_version

    @property
    def registry(self) -> Path:
        return self.package_root / "registry" / self.agribalyse_version

    @property
    def dashboard(self) -> Path:
        return self.package_root / "dashboard" / self.agribalyse_version

    @property
    def to_review(self) -> Path:
        return self.package_root / "to_review" / self.agribalyse_version

    @property
    def unlinked(self) -> Path:
        return self.package_root / "unlinked" / self.agribalyse_version

    @property
    def bw_package(self) -> Path:
        """Default output root of ``dds-build-bw-package`` (gitignored)."""
        return self.package_root / "bw_package" / self.agribalyse_version

    @property
    def bootstrap_brightway_dir(self) -> Path:
        """Private Brightway data directory used by ``dds-bootstrap-ecoinvent``.
        Lives under ``cache/`` so it never touches the user's own projects."""
        return self.cache / "bootstrap-brightway"

    # --- Source files -----------------------------------------------------

    @property
    def agribalyse_csv(self) -> Path:
        """ADEME's full SimaPro export of the release (local only, never
        committed). 3.2: ``AGB32_final.CSV``. 4.0: ``AGB40_WO_EI.CSV``, derived
        from the W/EI export by ``scripts/derive_40_wo_from_w_ei.py``."""
        return self.source / self.release.full_csv_name

    @property
    def agribalyse_csv_ecoinvent_free_xz(self) -> Path:
        """The committed export without the ``Copied from Ecoinvent`` and
        ``Adapted from Ecoinvent`` blocks.
        Written by ``dds-strip-ecoinvent``; read when the full CSV is absent."""
        return self.source / f"{self.release.csv_stem}_ecoinvent_free.CSV.xz"

    @property
    def agribalyse_csv_ecoinvent_free_cache(self) -> Path:
        """Decompressed copy of :pyattr:`agribalyse_csv_ecoinvent_free_xz`."""
        return self.cache / f"{self.release.csv_stem}_ecoinvent_free.CSV"

    @property
    def stripped_processes_json(self) -> Path:
        """Manifest of the blocks ``dds-strip-ecoinvent`` removed: process
        identifier, type and block sha256. No names, no amounts."""
        return self.source / self._release_file("stripped-ecoinvent-processes.json")

    @property
    def strip_additional_processes_json(self) -> Path:
        """Curated identifiers ``dds-strip-ecoinvent`` removes on top of the
        markers and the deletion list (identifier and reason, no names)."""
        return self.source / self._release_file("strip-additional-processes.json")

    @property
    def copied_unit_processes_json(self) -> Path:
        """SimaPro names of the stripped ``Copied from Ecoinvent`` **unit**
        processes. Names only. ``UnitCopyRebuilder`` rebuilds them from the
        user's ecoinvent snapshot."""
        return self.source / self._release_file("copied-unit-processes.json")

    @property
    def adapted_processes_json(self) -> Path:
        """ADEME's changes to the stripped ``Adapted from Ecoinvent`` datasets
        (source activity, removals, repoints, ADEME's own lines). No ecoinvent
        amount. ``AdaptedRebuilder`` applies them to the user's snapshot."""
        return self.source / self._release_file("adapted-processes.json")

    @property
    def adapted_aggregated_json(self) -> Path:
        """ADEME's stated adaptations of the aggregated (``Type: System``)
        adapted datasets, in terms of the source activity's inputs.
        Maintainer-curated; ``dds-derive-adaptations`` expands it."""
        return self.source / self._release_file("adapted-aggregated-datasets.json")

    @property
    def adapted_mixes_json(self) -> Path:
        """Adapted datasets that are ADEME's mix of other adapted datasets,
        restated as such (shares and ADEME's own lines). Maintainer-curated."""
        return self.source / self._release_file("adapted-mixes.json")

    @property
    def adapted_own_values_json(self) -> Path:
        """Adapted datasets documented as ADEME's own values; exempt from the
        deriver's explicit-share rule. Maintainer-curated, with the reason."""
        return self.source / self._release_file("adapted-own-values.json")

    @property
    def placeholder_xlsx(self) -> Path:
        return self.source / "placeholder_flow_classification.xlsx"

    @property
    def harmonised_flows_gz(self) -> Path:
        return self.source / "harmonised-flows-simple.json.gz"

    @property
    def ef_cf_parquet(self) -> Path:
        return self.source / "EF-LCIAMethod_CF(EF-v3.1)__lciamethods_CF.parquet"

    @property
    def simapro_ef31_xlsx(self) -> Path:
        """SimaPro EF 3.1 (adapted) method export — the CF table ADEME used
        to compute the AGRIBALYSE 3.2 reference scores. Source for cross-
        checking our JRC-derived ``ef_cf_parquet`` (see FIX_DATA.md § 2)."""
        return self.source / "EF3.1 (adapted) (1).XLSX"

    @property
    def simapro_ef31_cache(self) -> Path:
        return self.cache / "simapro-EF31-adapted-cfs.parquet"

    # The correction artifacts below are re-derived per Agribalyse release
    # (spec §4): the 4.0 files start absent — every ingester treats a
    # missing file as an empty tier — and are repopulated from the 4.0
    # link-audit. The committed agribalyse-3.2-* originals stay in source/
    # for reference only; nothing reads them any more.

    @property
    def simapro_cf_synonyms_json(self) -> Path:
        """Curated elementary-flow name pairs (ecoinvent → SimaPro) consumed by
        ``SimaProCfFilter`` on top of the biosphere flowmap."""
        return self.source / "simapro-ef31-flow-synonyms.json"

    @property
    def biosphere_flowmap_json(self) -> Path:
        return self.source / self.release.biosphere_flowmap_name

    @property
    def edge_label_corrections_json(self) -> Path:
        return self.source / self._release_file("correct-ecoinvent-edge-labels.json")

    @property
    def delete_aggregated_processes_json(self) -> Path:
        return self.source / self._release_file("delete-aggregated-ecoinvent-processes.json")

    @property
    def delete_aggregated_products_json(self) -> Path:
        return self.source / self._release_file("delete-aggregated-ecoinvent-products.json")

    @property
    def llm_reviewed_xlsx(self) -> Path:
        return self.source / self._release_file("biosphere-residuals-llm-reviewed.xlsx")

    @property
    def curated_overrides_json(self) -> Path:
        return self.source / self.release.curated_overrides_name

    @property
    def extra_unit_conversions_json(self) -> Path:
        return self.source / self._release_file("extra-unit-conversions.json")

    @property
    def activity_location_overrides_json(self) -> Path:
        """Per-activity ISO-2 location overrides for AGB stand-ins whose
        aggregate location (GLO / RoW / RER) hides ADEME's intended
        regional context. Consumed by ``ActivityLocationOverrides`` →
        ``_col_id_to_location`` in the link pipeline."""
        return self.source / self._release_file("activity-location-overrides.json")

    @property
    def water_use_bio3_bridge_json(self) -> Path:
        """Curated EF v3.1 (adapted) water-use CF mapping to ecoinvent-
        3.9.1-biosphere flow codes. Replaces the broken SimaPro per-kg /
        per-m³ augmentation logic with explicit m³-normalised CFs.
        Consumed by ``MethodCfRegistryBuilder`` for the water-use method."""
        return self.source / "water-use-bio3-bridge.json"

    @property
    def ademe_reference_synthese_raw(self) -> Path:
        """ADEME's published results by food for the selected release (committed)."""
        return self.source / self.release.reference_synthese_name

    @property
    def agb32_pipeline_scores_parquet(self) -> Path:
        """AGB 3.2 pipeline-consistent scores — the View 2 baseline (spec §5).
        Exported from the 3.2 repo's ``dashboard/backtest/scores.parquet``."""
        return self.source / "agribalyse-3.2-pipeline-scores.parquet"

    @property
    def custom_technosphere_fixes_json(self) -> Path:
        return self.randonneur_packages / "agribalyse-3.2-custom-technosphere-fixes.json"

    @property
    def legacy_waste_successors_json(self) -> Path:
        """Curated ecoinvent 3.11 successors for retired ecoinvent-2-era
        waste-treatment datasets AGB 4.0 still references (committed —
        small curated nomenclature, same class as the custom fixes)."""
        return self.randonneur_packages / self._release_file("legacy-waste-successors.json")

    @property
    def ademe_technosphere_targets_json(self) -> Path:
        """ADEME's exact ecoinvent 3.11 targets for AGB 4.0 background
        references, derived from the licensed W/EI export by
        ``scripts/derive_40_ademe_targets.py``. Licensed-local (gitignored):
        the matcher applies it only when present."""
        return self.randonneur_packages / self._release_file("ademe-technosphere-targets.json")

    @property
    def agb40_w_ei_csv(self) -> Path:
        """ADEME's AGB 4.0 export WITH the ecoinvent background (Licensed
        Data — gitignored, never committed). Source for the ADEME-targets
        derivation only; the pipeline itself imports ``agribalyse_csv``."""
        return self.source / "AGB40_W_EI.CSV"

    @property
    def biosphere3_flows_json(self) -> Path:
        """One-time snapshot of biosphere3 flows lifted from bw2io (F6)."""
        return self.source / "biosphere3-flows.json"

    @property
    def ecoinvent_biosphere_flows_json(self) -> Path:
        """One-time snapshot of the ecoinvent biosphere database (F6)."""
        return self.source / f"ecoinvent-{self.resolved_ecoinvent_version}-biosphere-flows.json"

    @property
    def ecoinvent_activities_json(self) -> Path:
        """One-time snapshot of the ecoinvent activity nomenclature (F6)."""
        return self.source / f"ecoinvent-{self.resolved_ecoinvent_version}-cutoff-activities.json"

    @property
    def ef_methods_snapshot_json(self) -> Path:
        """EF method factors as ecoinvent publishes them against its own flows
        (licensed, gitignored). One file per ecoinvent version, so the
        snapshots of two releases sit side by side. A 3.2 clone bootstrapped
        before the file carried the version keeps working: its
        ``ef-v31-methods.json`` is read when the versioned file is absent."""
        ef_tag = "ef-v31-methods.json"
        versioned = self.source / f"ecoinvent-{self.resolved_ecoinvent_version}-{ef_tag}"
        legacy = self.source / ef_tag
        if not versioned.exists() and legacy.exists() and self.agribalyse_version == "3.2":
            return legacy
        return versioned

    @property
    def ecoinvent_exchanges_parquet(self) -> Path:
        """One-time snapshot of ecoinvent-3.9.1-cutoff exchanges (REFACTOR_FINAL F7).

        Required so the ScoringPackage carries the full ecoinvent supply
        chain — ``Database.process()``'s dependency walker is gone, so the
        exchanges have to live in the ``source/`` snapshot just like the
        biosphere/EF flow snapshots.
        """
        return self.source / f"ecoinvent-{self.resolved_ecoinvent_version}-cutoff-exchanges.parquet"

    @property
    def importer_cache_pkl(self) -> Path:
        return self.cache / "importer_cache.pkl"

    @property
    def linked_cache_pkl(self) -> Path:
        """Fully linked graph snapshot for the fast rescore path."""
        return self.cache / "linked_cache.pkl"

    @property
    def agribalyse_csv_request(self) -> Path:
        """Which CSV the last ``dds-link-all`` asked for (``auto``, ``full`` or
        ``ecoinvent-free``); commands that ask for none follow it."""
        return self.cache / "agribalyse_csv_request.txt"

    @property
    def parameter_overrides_csv(self) -> Path:
        """Local what-if parameter overrides (gitignored; cleared by ``dds-reset``)."""
        return self.source / self._release_file("parameter-overrides.csv")

    # --- Registry parquets ------------------------------------------------

    @property
    def registry_meta(self) -> Path:
        return self.registry / "registry.meta.json"

    @property
    def registry_parameters(self) -> Path:
        """Per-process parameter definitions (``dds-build-parameters``)."""
        return self.registry / "parameters.parquet"

    @property
    def registry_exchange_formulas(self) -> Path:
        """Exchange-formula table (``dds-build-parameters``)."""
        return self.registry / "exchange_formulas.parquet"

    @property
    def registry_mappings_biosphere(self) -> Path:
        return self.registry / "mappings_biosphere.parquet"

    @property
    def registry_mappings_technosphere(self) -> Path:
        return self.registry / "mappings_technosphere.parquet"

    @property
    def registry_unmatchable(self) -> Path:
        return self.registry / "unmatchable.parquet"

    @property
    def registry_unit_conversions(self) -> Path:
        return self.registry / "unit_conversions.parquet"

    @property
    def registry_unit_aliases(self) -> Path:
        return self.registry / "unit_aliases.parquet"

    @property
    def registry_context_normalisation(self) -> Path:
        return self.registry / "context_normalisation.parquet"

    @property
    def registry_deletions(self) -> Path:
        return self.registry / "deletions.parquet"

    @property
    def registry_edge_label_corrections(self) -> Path:
        return self.registry / "edge_label_corrections.parquet"

    @property
    def registry_target_index_ef(self) -> Path:
        return self.registry / "target_index_ef.parquet"

    @property
    def evea_wrong_geography_xlsx(self) -> Path:
        """EVEA's list of 2026-11-26 (sheet ``Wrong geo``): copies whose
        content is another geography than their name says. Licensed-local
        (the workbook also lists ecoinvent names and UUIDs): gitignored with
        the other EVEA side files. Read by ``derive_40_ademe_targets.py``."""
        return self.source / "evea-20261020-extras" / "evea-wrong-geography-20261126.xlsx"

    @property
    def registry_ademe_technosphere_targets(self) -> Path:
        """Materialised ADEME W/EI technosphere targets (licensed-local:
        gitignored, present only when the source datapackage was derived)."""
        return self.registry / "ademe_technosphere_targets.parquet"

    @property
    def registry_biosphere_catalog(self) -> Path:
        return self.registry / "biosphere_catalog.parquet"

    @property
    def registry_ecoinvent_catalog(self) -> Path:
        return self.registry / "ecoinvent_catalog.parquet"

    @property
    def registry_ef_flows(self) -> Path:
        return self.registry / "ef_flows.parquet"

    @property
    def registry_method_cfs_dir(self) -> Path:
        return self.registry / "method_cfs"

    @property
    def registry_method_cfs_index(self) -> Path:
        return self.registry_method_cfs_dir / "_index.json"

    @property
    def registry_product_catalog(self) -> Path:
        return self.registry / "product_catalog.parquet"

    @property
    def registry_activity_catalog(self) -> Path:
        """Label catalog keyed by the technosphere's own column id
        (``activity_id``): one row per matrix column, covering agribalyse
        foreground, ecoinvent background, and Allocator multifunctional
        splits. Built from the same run's ScoringPackage so it can never
        skew from the matrix. Consumed by the bundle's key resolver to
        name every activity/technosphere-flow in exports (e.g. Activity
        Browser); distinct from ``product_catalog`` (agribalyse-only,
        backtest product mapping)."""
        return self.registry / "activity_catalog.parquet"

    @property
    def registry_cf_comparison_join(self) -> Path:
        """Complete per-flow join of SimaPro adapted EF 3.1 CFs against the built
        registry CFs (one row per registry biosphere code × method, matched +
        registry-only). Written by ``dds-compare-cfs`` via
        :class:`reporting.CfComparisonJoinBuilder`; the matched rows are flattened
        to the dashboard by :pyattr:`dashboard_cf_comparison_csv`."""
        return self.registry / "cf_comparison_join.parquet"

    @property
    def registry_cf_comparison_by_code(self) -> Path:
        """Per-registry-``code`` SimaPro CF sidecar ``(code, method, cf_simapro,
        match_basis, name_simapro, name_registry)``. Written by ``dds-compare-cfs``
        via :class:`reporting.CfComparisonByCodeBuilder` (all 19 methods); consumed
        by :class:`reporting.SimaProCfLookup` to put SimaPro's properly-matched CF
        beside ours in the flow-decomposition toggle."""
        return self.registry / "cf_comparison_by_code.parquet"

    @property
    def scoring_packages_root(self) -> Path:
        return self.cache / "scoring_packages"

    # --- Dashboard / audit ------------------------------------------------

    @property
    def dashboard_run_report(self) -> Path:
        return self.dashboard / "run_report.json"

    @property
    def dashboard_characterization_audit(self) -> Path:
        """Receipt of the last characterization audit that was made, passed or failed,
        with the content hash of the candidate it describes. An audit that raises writes
        none, so the receipt can be older than the last candidate. Kept apart from
        :pyattr:`dashboard_run_report`, which points at the last package that was emitted
        and is what every consumer follows."""
        return self.dashboard / "characterization_audit.json"

    @property
    def dashboard_override_log(self) -> Path:
        return self.dashboard / "override_audit.parquet"

    @property
    def dashboard_suppressed_strategy_log(self) -> Path:
        return self.dashboard / "suppressed_strategies.parquet"

    @property
    def dashboard_drop_tally(self) -> Path:
        return self.dashboard / "drop_tally.json"

    @property
    def dashboard_link_log(self) -> Path:
        return self.dashboard / "link_all.log"

    @property
    def dashboard_backtest_dir(self) -> Path:
        return self.dashboard / "backtest"

    @property
    def dashboard_orphan_activities(self) -> Path:
        return self.dashboard / "orphan_activities.parquet"

    @property
    def dashboard_cf_comparison_csv(self) -> Path:
        """Flat CSV of the matched SimaPro-vs-registry per-flow comparisons,
        consumed by the dashboard's CF-comparison tab. Written by
        ``CfComparisonCsvEmitter`` — directly from ``dds-compare-cfs``, or
        re-flattened from :pyattr:`registry_cf_comparison_join` by
        ``dds-build-cf-comparison-csv``."""
        return self.dashboard / "cf_comparison.csv"

    @property
    def dashboard_backtest_pass1_csv(self) -> Path:
        """Per-product × method %-diff matrix the dashboard renders. Written by
        ``BacktestPass1Emitter``."""
        return self.dashboard / "backtest_pass1.csv"

    @property
    def dashboard_decomp_dir(self) -> Path:
        """Per-product flow-decomposition JSONs (``<code>.json``). Written by
        ``dds-build-flow-decomp``."""
        return self.dashboard / "decomp"

    @property
    def dashboard_outlier_reasons(self) -> Path:
        """Per-impact-category outlier explanations (the column-header / cell
        notes). Hand-curated; consumed by the dashboard's backtest tab."""
        return self.dashboard / "outlier_reasons.json"

    @property
    def dashboard_emissions_csv(self) -> Path:
        """View 1 — absolute per-product × per-method scores (M4)."""
        return self.dashboard / "emissions.csv"

    @property
    def dashboard_cross_version_csv(self) -> Path:
        """View 2 — AGB 4.0 vs 3.2 %Δ joined on CIQUAL (M4)."""
        return self.dashboard / "cross_version.csv"

    @property
    def dashboard_cross_version_meta(self) -> Path:
        """View 2 manifest — added/dropped products between versions."""
        return self.dashboard / "cross_version_meta.json"

    @property
    def dashboard_vs_evea_csv(self) -> Path:
        """View 3 — our 4.0 scores vs EVEA's official results, %Δ joined
        on CIQUAL, from the shipped EVEA results sheet."""
        return self.dashboard / "vs_evea.csv"

    @property
    def dashboard_vs_evea_meta(self) -> Path:
        """View 3 manifest — products present in only one of the sets."""
        return self.dashboard / "vs_evea_meta.json"

    @property
    def evea_40_synthese_xlsx(self) -> Path:
        """EVEA's official per-product AGB 4.0 impact results (share
        2026-10-21, export 2026-10-20), shipped with the repository since
        the public release of AGRIBALYSE 4.0. The 2026-08-12 sheet is
        archived under ``source/archive-20260730/``."""
        return self.source / "Impacts AGB40 final.xlsx"

    @property
    def dashboard_product_reasons(self) -> Path:
        """Per-product × outlier-impact explanations, authored by an LLM pass
        over the flow decomposition. Written by ``dds-build-product-reasons``;
        rendered above the impact-level note in the cell tooltip."""
        return self.dashboard / "product_reasons.json"

    # --- Helpers ----------------------------------------------------------

    def ensure_runtime_dirs(self) -> None:
        """Create runtime directories if missing. ``source/`` is never created here."""
        for d in (
            self.cache,
            self.registry,
            self.dashboard,
            self.to_review,
            self.unlinked,
            self.dashboard_backtest_dir,
            self.scoring_packages_root,
        ):
            d.mkdir(parents=True, exist_ok=True)
