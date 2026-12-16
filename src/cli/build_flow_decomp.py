"""``dds-build-flow-decomp`` — one-shot build of per-product flow JSONs.

Loads the cached :class:`~scoring.scoring_package.ScoringPackage` (the
same one ``dds-backtest`` / ``dds-decompose-score`` consume) and the
backtest ``scores.parquet`` (filter ``mapped == True``), then walks
every product × every short-id method in
:class:`~reporting.backtest_dashboard_csv.BacktestPass1Emitter` and
writes one JSON per product to ``--out`` (default
``dashboard/decomp/``). The dashboard fetches these lazily on cell
click.

Standalone by design — not wired into ``dds-backtest`` so a backtest
run does not pay the 3-5 minute decomposition cost. Re-run this CLI
after the registry or scoring package changes.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import pandas as pd

from cli._base import BaseCli
from cli.decompose_score import MethodAliases
from core.logging import Logging
from reporting.backtest_dashboard_csv import BacktestPass1Emitter
from reporting.flow_decomposition import FlowDecompositionEmitter
from reporting.simapro_cf_lookup import SimaProCfLookup
from scoring.decomposer import ScoreDecomposer
from scoring.product_catalog import ProductCatalog
from scoring.scoring_package_locator import ScoringPackageLocator


@dataclass
class BuildFlowDecompCli(BaseCli):
    PROG: ClassVar[str] = "cli.build_flow_decomp"
    DESCRIPTION: ClassVar[str] = (
        "Build per-product flow-decomposition JSONs under dashboard/decomp/ "
        "for the backtest dashboard's drill-down panel. One-shot; rerun "
        "after the registry or scoring package changes."
    )

    @classmethod
    def parser(cls) -> argparse.ArgumentParser:
        p = super().parser()
        p.add_argument(
            "--top-n",
            type=int,
            default=25,
            help="Per (product, method), keep this many flows by |contribution| (default: 25).",
        )
        p.add_argument(
            "--out",
            type=Path,
            default=None,
            help="Output directory (default: <dashboard>/decomp).",
        )
        p.add_argument(
            "--solver",
            choices=("scipy", "pardiso"),
            default="pardiso",
            help=(
                "Linear solver for A^-1 d. 'pardiso' (needs pypardiso) is the "
                "default because it is fast; 'scipy' works too, more slowly, "
                "and uses UMFPACK if scikit-umfpack is installed."
            ),
        )
        return p

    def execute(self, args: argparse.Namespace) -> None:
        package = self._load_package()
        product_catalog = ProductCatalog.load(self.settings.paths.registry_product_catalog)
        biosphere = pd.read_parquet(self.settings.paths.registry_biosphere_catalog)
        scores_df = self._load_scores_df()
        out_dir = args.out if args.out is not None else (self.settings.paths.dashboard / "decomp")

        unknown = set(BacktestPass1Emitter.SHORT_ORDER) - set(MethodAliases.SHORT_TO_FULL)
        if unknown:
            raise ValueError(
                f"BacktestPass1Emitter.SHORT_ORDER has aliases not in MethodAliases: "
                f"{sorted(unknown)}. Add them to MethodAliases.SHORT_TO_FULL."
            )
        # Remap each alias onto the package's registered method keys —
        # the alias table pins the ecoinvent-release namespace, the 4.0
        # package registers ecoinvent-3.11 (suffix match, same as
        # dds-decompose-score). A package carrying a subset of the 19
        # methods is legitimate; skip the missing ones (their dashboard
        # cells simply have no drill-down JSON) instead of failing the
        # whole build.
        method_short_to_full: dict[str, tuple[str, ...]] = {}
        registered = list(package.methods)
        for short in BacktestPass1Emitter.SHORT_ORDER:
            try:
                method_short_to_full[short] = MethodAliases.match_registered(
                    MethodAliases.resolve(short), registered
                )
            except ValueError:
                Logging.get(self.PROG).warning(
                    "flow_decomp.method_not_registered",
                    short=short,
                    hint="scoring package carries a method subset; cell has no drill-down",
                )

        decomposer = ScoreDecomposer(
            package=package,
            product_catalog=product_catalog,
            biosphere_catalog=biosphere,
            use_pardiso=(args.solver == "pardiso"),
        )
        emitter = FlowDecompositionEmitter(
            decomposer=decomposer,
            biosphere_catalog=biosphere,
            method_short_to_full=method_short_to_full,
            out_dir=out_dir,
            top_n=args.top_n,
            simapro_cf=self._load_simapro_cf(),
        )
        emitter.write(scores_df)

    # ------------------------------------------------------------------

    def _load_package(self):
        return ScoringPackageLocator(settings=self.settings).load()

    def _load_scores_df(self) -> pd.DataFrame:
        scores_path = self.settings.paths.dashboard_backtest_dir / "scores.parquet"
        if not scores_path.exists():
            raise FileNotFoundError(
                f"scores.parquet not found at {scores_path}. Run dds-backtest first."
            )
        scores = pd.read_parquet(scores_path)
        # CIQUAL products outside the backtest reference are scored by
        # dds-build-score-views and persisted as a sidecar; decompose them too.
        extra_path = scores_path.with_name("scores_unreferenced.parquet")
        if extra_path.exists():
            extra = pd.read_parquet(extra_path)
            if len(extra):
                scores = pd.concat([scores, extra], ignore_index=True)
        return scores

    def _load_simapro_cf(self) -> SimaProCfLookup | None:
        """Per-flow SimaPro CFs for the side-by-side comparison column.

        Sourced from the properly-matched CF-comparison sidecar. Optional: if
        the sidecar is missing the panel still renders (SimaPro column shows
        em-dashes). Rebuild it with ``dds-compare-cfs``.
        """
        by_code_path = self.settings.paths.registry_cf_comparison_by_code
        if not by_code_path.exists():
            Logging.get(self.PROG).warning(
                "flow_decomp.simapro_cf_missing",
                path=str(by_code_path),
                hint="run dds-compare-cfs to enable the SimaPro CF column",
            )
            return None
        return SimaProCfLookup.from_parquet(by_code_path)


def main() -> int:
    return BuildFlowDecompCli().run()


if __name__ == "__main__":
    sys.exit(main())
