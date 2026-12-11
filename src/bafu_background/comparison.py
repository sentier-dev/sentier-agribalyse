"""``BafuComparison``: Agribalyse on the ecoinvent background vs on the BAFU background.

Produces two tables from one set of inputs:

* ``products``: every kept Agribalyse dataset scored on both backgrounds;
* ``pairs``: every mapping line, the replacement's impact relative to the
  impact of the dataset it replaces, for the same quantity.

Both backgrounds are characterised with the same EF 3.1 factors.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar

import numpy as np
import pandas as pd

from bafu_background.agb_system import AgbSystem
from bafu_background.background_swap import BackgroundSwap, SwapResult
from bafu_background.bafu_source import EfCategory
from bafu_background.mapping_line import ResolvedLine, TargetKind


@dataclass(frozen=True)
class ComparisonResult:
    products: pd.DataFrame
    pairs: pd.DataFrame
    lines: pd.DataFrame
    unmapped_inputs: pd.DataFrame
    drivers: pd.DataFrame
    checks: dict[str, float | int]


@dataclass(frozen=True)
class BafuComparison:
    system: AgbSystem
    categories: tuple[EfCategory, ...]
    factors: np.ndarray
    """``(n_bioflows, n_categories)`` EF factors in ``system.bioflow_ids`` order."""

    bafu_scores: pd.DataFrame
    """``code, name, location, unit`` + one column per category short."""

    NEAR_ZERO: ClassVar[float] = 1e-6
    """A score below this share of the category's median score has no ratio."""

    TOP_MOVERS: ClassVar[int] = 200
    """Datasets (largest climate shift first) , relative, that get their main drivers named."""

    def run(self, lines: Sequence[ResolvedLine], kept: np.ndarray) -> ComparisonResult:
        """``kept``: positions (in ``system.activities``) of the datasets to report."""
        shorts = [c.short for c in self.categories]
        direct = self.system.direct_impacts(self.factors)
        full = self.system.solver.solve_transposed(self.system.technosphere, direct)
        bafu = {
            str(code): row
            for code, row in zip(
                self.bafu_scores["code"],
                self.bafu_scores[shorts].to_numpy(dtype=float),
                strict=True,
            )
        }
        demand = np.zeros(self.system.n)
        demand[kept] = 1.0
        swap = BackgroundSwap(self.system)
        reference = swap.reference(direct, full)
        swapped = swap.swapped(direct, full, lines, bafu, demand)

        foreground = self.system.foreground
        local = np.full(self.system.n, -1, dtype=np.int64)
        local[foreground] = np.arange(len(foreground))
        scale = np.abs(full[foreground]).max(axis=0)
        gap = np.abs(reference - full[foreground]) / np.maximum(scale, np.finfo(float).tiny)

        usage = self.system.total_output(demand)

        products = self._products(kept, full, swapped, local, shorts)
        pairs = self._pairs(lines, full, swapped, local, bafu, usage, shorts)
        unmapped = self._unmapped(swapped, full, usage, shorts)
        drivers = self._drivers(products, kept, full, swapped, local, lines, shorts)
        checks = {
            "block_method_max_gap": float(gap.max()),
            "n_kept": len(kept),
            "n_lines": len(lines),
            "n_lines_usable": int(sum(line.usable for line in lines)),
            "n_self_targets": swapped.n_self_targets,
            "n_unmapped_ecoinvent_inputs": len(unmapped),
        }
        return ComparisonResult(
            products=products,
            pairs=pairs,
            lines=self._lines(lines),
            unmapped_inputs=unmapped,
            drivers=drivers,
            checks=checks,
        )

    def _products(
        self,
        kept: np.ndarray,
        full: np.ndarray,
        swapped: SwapResult,
        local: np.ndarray,
        shorts: list[str],
    ) -> pd.DataFrame:
        meta = self.system.activities.iloc[kept][
            ["code", "name", "reference_product", "unit", "location"]
        ].reset_index(drop=True)
        ecoinvent, bafu = full[kept], swapped.scores[local[kept]]
        floor = self._floor(full[kept])
        frames = [meta]
        for k, short in enumerate(shorts):
            base, new = ecoinvent[:, k], bafu[:, k]
            with np.errstate(divide="ignore", invalid="ignore"):
                pct = np.where(np.abs(base) > floor[k], 100.0 * (new - base) / np.abs(base), np.nan)
            frames.append(
                pd.DataFrame(
                    {f"{short}_ecoinvent": base, f"{short}_bafu": new, f"{short}_pct": pct}
                )
            )
        if "climate" in shorts:
            k = shorts.index("climate")
            covered = swapped.scores_without_unmapped[local[kept], k]
            with np.errstate(divide="ignore", invalid="ignore"):
                share = np.where(
                    np.abs(bafu[:, k]) > floor[k],
                    100.0 * (bafu[:, k] - covered) / bafu[:, k],
                    np.nan,
                )
            frames.append(pd.DataFrame({"climate_bafu_still_from_ecoinvent_pct": share}))
        return pd.concat(frames, axis=1)

    def _pairs(
        self,
        lines: Sequence[ResolvedLine],
        full: np.ndarray,
        swapped: SwapResult,
        local: np.ndarray,
        bafu: dict[str, np.ndarray],
        usage: np.ndarray,
        shorts: list[str],
    ) -> pd.DataFrame:
        floor = self._floor(full)
        climate = shorts.index("climate") if "climate" in shorts else 0
        rows = []
        for line in lines:
            if not line.usable:
                continue
            j = int(line.replaced_position)
            amount = float(line.target_per_replaced or 0.0)
            # A replaced Agribalyse dataset is compared on its ecoinvent-background score.
            base = full[j]
            if line.line.target_kind is TargetKind.BAFU:
                target = bafu[line.target_bafu_code]
            elif line.line.target_kind is TargetKind.AGRIBALYSE:
                target = swapped.scores[local[int(line.target_position)]]
            else:
                target = np.zeros(len(shorts))
            new = amount * target
            with np.errstate(divide="ignore", invalid="ignore"):
                ratio = np.where(np.abs(base) > floor, new / base, np.nan)
            row = {
                "source_file": line.line.source_file,
                "line": line.line.line,
                "replaced": line.line.replaced_name,
                "replaced_unit": self.system.activities.at[j, "unit"],
                "target_kind": line.line.target_kind.value,
                "target": line.line.target_name or "Dummy",
                "target_location": line.line.target_location,
                "target_per_replaced": amount,
                "tech_grade": line.line.tech_grade,
                "geo_grade": line.line.geo_grade,
                "usage": float(usage[j]),
                "usage_climate": float(usage[j] * base[climate]),
            }
            for k, short in enumerate(shorts):
                row[f"{short}_ratio"] = float(ratio[k])
                row[f"{short}_target"] = float(new[k])
            rows.append(row)
        return pd.DataFrame(rows)

    def _unmapped(
        self, swapped: SwapResult, full: np.ndarray, usage: np.ndarray, shorts: list[str]
    ) -> pd.DataFrame:
        """Uncovered ecoinvent inputs the swapped system still calls, largest
        climate contribution first."""
        frame = swapped.unmapped_inputs
        frame = frame[frame["usage"].abs() > 0].reset_index(drop=True)
        positions = frame["position"].to_numpy(dtype=np.int64)
        meta = self.system.activities.iloc[positions][
            ["name", "reference_product", "location", "unit"]
        ].reset_index(drop=True)
        climate = shorts.index("climate") if "climate" in shorts else 0
        out = pd.concat([meta, frame.drop(columns=["position"])], axis=1)
        out["usage_climate"] = out["usage"] * full[positions, climate]
        return out.sort_values("usage_climate", ascending=False, key=np.abs).reset_index(drop=True)

    @classmethod
    def _floor(cls, scores: np.ndarray) -> np.ndarray:
        """Per category: the size below which a score counts as zero."""
        magnitude = np.abs(scores)
        magnitude = np.where(magnitude > 0, magnitude, np.nan)
        return cls.NEAR_ZERO * np.nan_to_num(np.nanmedian(magnitude, axis=0))

    def _drivers(
        self,
        products: pd.DataFrame,
        kept: np.ndarray,
        full: np.ndarray,
        swapped: SwapResult,
        local: np.ndarray,
        lines: Sequence[ResolvedLine],
        shorts: list[str],
    ) -> pd.DataFrame:
        """For the datasets whose climate score moves most: the replaced datasets
        that carry the shift. ``contribution`` = amount called through the swapped
        system x (score of the replacement - ecoinvent score). Replacements by
        another Agribalyse dataset act inside the system and are not listed."""
        if "climate" not in shorts or products.empty:
            return pd.DataFrame()
        k = shorts.index("climate")
        shift = (products["climate_bafu"] - products["climate_ecoinvent"]).to_numpy()
        relative = np.nan_to_num(products["climate_pct"].to_numpy(dtype=float))
        movers = np.argsort(-np.abs(relative))[: self.TOP_MOVERS]
        demand = np.zeros((swapped.block.shape[0], len(movers)))
        demand[local[kept[movers]], np.arange(len(movers))] = 1.0
        called = np.asarray(swapped.boundary @ self.system.solver.solve(swapped.block, demand))
        delta = swapped.unit_scores[:, k] - full[:, k]
        contribution = called * delta[:, None]
        target = {
            int(line.replaced_position): line.line.target_name or "Dummy"
            for line in lines
            if line.usable
        }
        rows = []
        for column, mover in enumerate(movers):
            top = np.argsort(-np.abs(contribution[:, column]))[:5]
            for rank, j in enumerate(top, start=1):
                if contribution[j, column] == 0:
                    break
                rows.append(
                    {
                        "dataset": products["name"].iloc[mover],
                        "climate_shift": shift[mover],
                        "rank": rank,
                        "replaced": self.system.activities.at[int(j), "name"],
                        "replaced_location": self.system.activities.at[int(j), "location"],
                        "replacement": target.get(int(j), ""),
                        "amount_called": called[j, column],
                        "contribution": contribution[j, column],
                    }
                )
        return pd.DataFrame(rows)

    def _lines(self, lines: Sequence[ResolvedLine]) -> pd.DataFrame:
        """Every mapping line with its outcome and the dataset of our system
        it was read as (``found_as``)."""
        activities = self.system.activities
        return pd.DataFrame(
            [
                {
                    "source_file": line.line.source_file,
                    "line": line.line.line,
                    "status": line.status,
                    "earlier_line": line.earlier_line,
                    "replaced": line.line.replaced_name,
                    "found_as": None
                    if line.replaced_position is None
                    else " | ".join(
                        str(activities.at[int(line.replaced_position), column])
                        for column in ("name", "location")
                        if activities.at[int(line.replaced_position), column]
                    ),
                    "target_kind": line.line.target_kind.value,
                    "target": line.line.target_name,
                    "target_location": line.line.target_location,
                    "ademe_factor": line.line.replaced_per_target,
                    "target_per_replaced": line.target_per_replaced,
                }
                for line in lines
            ]
        )
