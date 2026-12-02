"""``python -m cli.build_score_views`` — emit the M4 dashboard score views.

Reads the full-catalog backtest scores (``dashboard/backtest/scores.parquet``,
written by ``dds-backtest``) and the committed AGB 3.2 pipeline baseline
(``source/agribalyse-3.2-pipeline-scores.parquet``), and writes:

* ``dashboard/emissions.csv`` — View 1, absolute scores;
* ``dashboard/cross_version.csv`` + ``dashboard/cross_version_meta.json``
  — View 2, %Δ vs AGB 3.2 with the added/dropped manifest.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from typing import ClassVar

import pandas as pd

from cli._base import BaseCli
from core.logging import Logging
from reporting.evea_reference import Evea40ReferenceScores
from reporting.score_views import (
    Catalog40NameResolver,
    CrossVersionCsvEmitter,
    EmissionViewCsvEmitter,
    ScoreViewsReport,
    UnreferencedCiqualFinder,
    VsEveaCsvEmitter,
)


@dataclass
class BuildScoreViewsCli(BaseCli):
    PROG: ClassVar[str] = "cli.build_score_views"
    DESCRIPTION: ClassVar[str] = (
        "Emit the dashboard score views: absolute emissions (View 1) and "
        "the AGB 4.0 vs 3.2 cross-version comparison (View 2)."
    )

    @classmethod
    def parser(cls) -> argparse.ArgumentParser:
        p = super().parser()
        p.add_argument(
            "--skip-unreferenced",
            action="store_true",
            help="Don't score CIQUAL products missing from the backtest set "
            "(View 1 then covers only reference-mapped products).",
        )
        p.add_argument("--solver", choices=("scipy", "pardiso"), default="pardiso")
        return p

    def execute(self, args: argparse.Namespace) -> None:
        log = Logging.get(self.PROG)
        paths = self.settings.paths

        scores_40 = pd.read_parquet(paths.dashboard_backtest_dir / "scores.parquet")
        if not args.skip_unreferenced:
            extra = self._score_unreferenced(scores_40, use_pardiso=args.solver == "pardiso")
            # Persist next to scores.parquet so dds-build-flow-decomp walks
            # these products too (otherwise: 'no decomposition file').
            extra.to_parquet(
                paths.dashboard_backtest_dir / "scores_unreferenced.parquet", index=False
            )
            if len(extra):
                scores_40 = pd.concat([scores_40, extra], ignore_index=True)
                log.info("score_views.unreferenced_scored", n=len(extra))
        # The backtest rows carry the ADEME reference's 3.2 LCI Name; show
        # the 4.0 process actually scored instead (registry catalog name).
        catalog = pd.read_parquet(paths.registry_product_catalog)
        scores_40 = Catalog40NameResolver(catalog=catalog).apply(scores_40)

        baseline = paths.agb32_pipeline_scores_parquet
        if not baseline.exists():
            raise FileNotFoundError(
                f"AGB 3.2 baseline scores missing: {baseline}. Export "
                f"dashboard/backtest/scores.parquet from the 3.2 pipeline "
                f"(sentier-agribalyse) and commit it at this path."
            )
        scores_32 = pd.read_parquet(baseline)

        n_emissions = EmissionViewCsvEmitter(out_path=paths.dashboard_emissions_csv).emit(scores_40)
        n_cross = CrossVersionCsvEmitter(
            out_path=paths.dashboard_cross_version_csv,
            meta_path=paths.dashboard_cross_version_meta,
        ).emit(scores_40, scores_32)

        # View 3 — vs EVEA's official 4.0 results (licensed-local, optional).
        n_evea = 0
        if paths.evea_40_synthese_xlsx.exists():
            scores_evea = Evea40ReferenceScores(path=paths.evea_40_synthese_xlsx).read()
            n_evea = VsEveaCsvEmitter(
                out_path=paths.dashboard_vs_evea_csv,
                meta_path=paths.dashboard_vs_evea_meta,
            ).emit(scores_40, scores_evea)
            log.info("score_views.vs_evea", n=n_evea)
        else:
            log.info("score_views.vs_evea_skipped", reason="EVEA xlsx absent (licensed-local)")

        report = ScoreViewsReport(
            n_emission_rows=n_emissions, n_cross_version_rows=n_cross, n_vs_evea_rows=n_evea
        )
        log.info("score_views.built", **report.as_dict())
        print(json.dumps(report.as_dict(), indent=2, sort_keys=True))

    def _score_unreferenced(self, scores_40: pd.DataFrame, *, use_pardiso: bool) -> pd.DataFrame:
        """Score CIQUAL products absent from the backtest's reference set.

        Local imports keep the scoring stack out of the module import path
        (same convention as the other CLIs — bw-free, heavy deps deferred).
        """
        from scoring.exchange_frame_builder import ExchangeFrameBuilder
        from scoring.native_scorer import NativeLciaScorer
        from scoring.scoring_package import ScoringPackageStore

        paths = self.settings.paths
        catalog = pd.read_parquet(paths.registry_product_catalog)
        scored = set(scores_40["Code CIQUAL"].astype(str))
        missing = UnreferencedCiqualFinder().find(catalog, scored)
        if missing.empty:
            return pd.DataFrame(columns=scores_40.columns)

        report = json.loads(paths.dashboard_run_report.read_text())
        content_hash = report["stages"]["scoring_package"]["content_hash"]
        pkg = ScoringPackageStore(root=paths.scoring_packages_root).read(content_hash)
        scorer = NativeLciaScorer(package=pkg, use_pardiso=use_pardiso)
        prods = [
            ((r.database, r.code), ExchangeFrameBuilder.flow_id_for((r.database, r.code)))
            for r in missing.itertuples()
        ]
        results = scorer.score(prods, list(pkg.methods))

        rows = []
        for r in missing.itertuples():
            res = results.get((r.database, r.code))
            if res is None:
                continue
            record = {
                "Code AGB": r.ciqual,
                "Code CIQUAL": r.ciqual,
                "Nom du Produit": r.name.split(" | ")[0],
                "LCI Name": r.name,
                "mapped": True,
                "product_db": r.database,
                "product_code": r.code,
            }
            for method, value in res.scores.items():
                record[f"computed_{method[2]}"] = value
            rows.append(record)
        return pd.DataFrame(rows)


def main() -> int:
    return BuildScoreViewsCli().run()


if __name__ == "__main__":
    sys.exit(main())
