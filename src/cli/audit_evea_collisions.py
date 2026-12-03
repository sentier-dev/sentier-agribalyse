"""``dds-audit-evea-collisions`` — find and measure EVEA library name collisions.

Reads the licensed W/EI export (``source/AGB40_W_EI.CSV``), lists every
``Copied from Ecoinvent`` block whose SimaPro name and ecoinvent identity
disagree (see :mod:`reporting.evea_collisions`), and measures each one on the
current scoring package: the AGB foreground's inputs are re-pointed from the
intended dataset to the one EVEA actually used, and all CIQUAL products are
rescored against EVEA's official results.

Outputs (both gitignored, licensed-local):

* ``to_review/evea_name_collisions.csv`` — one row per collision with the
  number of foreground edges it affects and the products it moves.
* ``dashboard/product_reasons.json`` — per-product notes for the outlier
  cells a collision closes (rendered in the dashboard cell tooltip).

Needs the backtest (``dashboard/backtest/scores.parquet``) and the EVEA xlsx.

Usage::

    dds-audit-evea-collisions [--threshold 30] [--solver pardiso|scipy]
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from typing import ClassVar

import numpy as np
import pandas as pd

from cli._base import BaseCli
from core.logging import Logging
from reporting.backtest_dashboard_csv import BacktestPass1Emitter
from reporting.evea_collisions import (
    AdjointScorer,
    Collision,
    CollisionDetector,
    CopiedBlockScanner,
    EveaDelta,
    ForegroundRerouter,
    ProductNoteWriter,
)
from reporting.evea_reference import Evea40ReferenceScores
from scoring.exchange_frame_builder import ExchangeFrameBuilder
from scoring.scoring_package_locator import ScoringPackageLocator

ABOUT = (
    "Per-product explanations for cells where our AGB 4.0 score deviates from "
    "EVEA's official 4.0 results beyond the outlier threshold and the deviation is "
    "caused by a name/identity collision in EVEA's SimaPro library: the entry the "
    "recipe references by name holds a different ecoinvent dataset. Each note is "
    "measured, not inferred: the cell is rescored with the dataset EVEA used. "
    "Written by dds-audit-evea-collisions."
)


@dataclass
class AuditEveaCollisionsCli(BaseCli):
    PROG: ClassVar[str] = "cli.audit_evea_collisions"
    DESCRIPTION: ClassVar[str] = (
        "List name/identity collisions in EVEA's library (W/EI export), measure "
        "their effect on every product, and write the dashboard product notes."
    )

    @classmethod
    def parser(cls) -> argparse.ArgumentParser:
        p = super().parser()
        p.add_argument("--threshold", type=float, default=30.0, help="Outlier |%%Δ| (default 30).")
        p.add_argument("--solver", choices=("pardiso", "scipy"), default="pardiso")
        return p

    def execute(self, args: argparse.Namespace) -> None:
        log = Logging.get(self.PROG)
        paths = self.settings.paths
        if not paths.agb40_w_ei_csv.exists():
            raise FileNotFoundError(
                f"{paths.agb40_w_ei_csv} not found: this audit needs ADEME's licensed W/EI export."
            )
        catalog = pd.read_parquet(paths.registry_ecoinvent_catalog)
        ei_db = str(catalog["database"].iloc[0])
        collisions = CollisionDetector(catalog=catalog).detect(
            CopiedBlockScanner(path=paths.agb40_w_ei_csv).scan()
        )
        log.info("evea_collisions.detected", n=len(collisions))

        package = ScoringPackageLocator(settings=self.settings).load()
        tech = package.technosphere
        a0 = tech.matrix.tocsr()
        fg = self._foreground_mask(tech.col_id_to_idx, a0.shape[1])
        rows = self._product_rows(tech.row_id_to_idx)
        methods, corrections = self._methods(package)
        evea = self._evea()
        scorer = AdjointScorer(use_pardiso=args.solver == "pardiso")
        delta = EveaDelta()

        base = delta.pct(self._scores(scorer, a0, package, methods, corrections, rows), evea)
        rerouter = ForegroundRerouter(foreground_cols=fg)
        scenarios: dict[Collision, pd.DataFrame] = {}
        report = []
        for col in collisions:
            r_from = tech.row_id_to_idx.get(
                ExchangeFrameBuilder.flow_id_for((ei_db, col.intended_code))
            )
            r_to = tech.row_id_to_idx.get(
                ExchangeFrameBuilder.flow_id_for((ei_db, col.actual_code))
            )
            n_edges = 0
            if r_from is not None and r_to is not None:
                n_edges = int(self._edge_count(a0, r_from, fg))
            moved = 0
            if n_edges:
                a1 = rerouter.reroute(a0, r_from, r_to)
                after = delta.pct(
                    self._scores(scorer, a1, package, methods, corrections, rows), evea
                )
                scenarios[col] = after
                moved = int(((after - base).abs() > 1.0).any(axis=1).sum())
            report.append(
                {
                    "sp_name": col.sp_name,
                    "intended": col.intended_label,
                    "evea_holds": col.actual_label,
                    "foreground_edges": n_edges,
                    "products_moved_gt_1pt": moved,
                }
            )
            log.info("evea_collisions.measured", name=col.sp_name, edges=n_edges, products=moved)

        out_csv = paths.to_review / "evea_name_collisions.csv"
        out_csv.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(report).sort_values("products_moved_gt_1pt", ascending=False).to_csv(
            out_csv, index=False
        )
        notes = ProductNoteWriter(threshold_pct=args.threshold).notes(base, scenarios)
        payload = {"_about": ABOUT, **dict(sorted(notes.items()))}
        paths.dashboard_product_reasons.write_text(
            json.dumps(payload, indent=1, ensure_ascii=False)
        )
        log.info(
            "evea_collisions.written",
            csv=str(out_csv),
            products_with_notes=len(notes),
            cells=sum(len(v) for v in notes.values()),
        )

    # ------------------------------------------------------------------

    def _foreground_mask(self, col_id_to_idx: dict, n: int) -> np.ndarray:
        cat = pd.read_parquet(self.settings.paths.registry_activity_catalog)
        fg_ids = set(
            cat.loc[cat["database"] == self.settings.resolved_agribalyse_db_name, "activity_id"]
        )
        mask = np.zeros(n, dtype=bool)
        for aid, idx in col_id_to_idx.items():
            if int(aid) in fg_ids:
                mask[idx] = True
        return mask

    def _product_rows(self, row_id_to_idx: dict) -> dict[str, int]:
        scores = pd.read_parquet(self.settings.paths.dashboard_backtest_dir / "scores.parquet")
        rows: dict[str, int] = {}
        for code, db, pcode in scores[["Code AGB", "product_db", "product_code"]].itertuples(
            index=False
        ):
            idx = row_id_to_idx.get(ExchangeFrameBuilder.flow_id_for((str(db), str(pcode))))
            if idx is not None:
                rows[str(code)] = idx
        return rows

    @staticmethod
    def _methods(package) -> tuple[dict, dict]:
        long_to_short = BacktestPass1Emitter.LONG_TO_SHORT
        methods, corrections = {}, {}
        for key, q in package.methods.items():
            short = long_to_short.get(key[2])
            if short is None:
                continue
            methods[short] = q
            if key in package.corrections:
                corrections[short] = package.corrections[key]
        return methods, corrections

    def _evea(self) -> pd.DataFrame:
        ref = Evea40ReferenceScores(path=self.settings.paths.evea_40_synthese_xlsx).read()
        ref = ref.set_index("Code AGB")
        cols = {
            f"computed_{long}": short for long, short in BacktestPass1Emitter.LONG_TO_SHORT.items()
        }
        return ref[[c for c in cols if c in ref.columns]].rename(columns=cols)

    @staticmethod
    def _scores(scorer, a, package, methods, corrections, rows) -> pd.DataFrame:
        y = scorer.unit_scores(a, package.biosphere.matrix, methods, corrections)
        codes = list(rows)
        idx = np.array([rows[c] for c in codes])
        return pd.DataFrame({m: v[idx] for m, v in y.items()}, index=codes)

    @staticmethod
    def _edge_count(a, row: int, fg: np.ndarray) -> int:
        r = a.getrow(row)
        return int(sum(1 for j in r.indices if j != row and fg[j]))


def main() -> int:
    return AuditEveaCollisionsCli().run()


if __name__ == "__main__":
    raise SystemExit(main())
