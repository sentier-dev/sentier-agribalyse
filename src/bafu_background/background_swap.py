"""``BackgroundSwap``: Agribalyse scores on another background, without a merged database.

Agribalyse activities (the foreground block ``F``) are solved alone. What
stands behind an input from outside the block enters as a score per unit:

    g_p = d_p - sum_j M[j, p] * s_j          (j outside F; M[j, p] < 0 for an input)
    M_FF^T x = g                             x_p = score of Agribalyse activity p

With ``s_j`` = ecoinvent score of ``j`` this reproduces the full Agribalyse x
ecoinvent system. For the BAFU background each mapping line changes one row:

* BAFU target:  ``s_j`` = BAFU score x units of target per unit replaced;
* Dummy:        ``s_j`` = 0;
* Agribalyse target ``k``: the input moves to row ``k`` inside the block.

A replaced dataset can itself be an Agribalyse activity (the ``Adapted from
Ecoinvent`` datasets): its row is then treated like an outside row. Inputs
from ecoinvent that no mapping line covers keep their ecoinvent score and are
reported.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import sparse as sp

from bafu_background.agb_system import AgbSystem
from bafu_background.mapping_line import ResolvedLine, TargetKind


@dataclass(frozen=True)
class SwapResult:
    scores: np.ndarray
    """``(n_foreground, n_methods)`` in ``AgbSystem.foreground`` order."""

    unmapped_inputs: pd.DataFrame
    """ecoinvent inputs no line covers: ``position, n_consumers, direct_amount,
    usage`` (output called by the demand through the swapped block)."""

    n_self_targets: int
    """Inputs whose Agribalyse target is the consumer itself (left unchanged)."""

    block: sp.csc_matrix
    """The swapped Agribalyse block (foreground order on both axes)."""

    boundary: sp.csr_matrix
    """``(n_activities, n_foreground)``: amount of each outside dataset that a
    foreground activity takes directly (positive for an input)."""

    unit_scores: np.ndarray
    """``(n_activities, n_methods)``: score per unit behind each outside row."""

    scores_without_unmapped: np.ndarray
    """Same solve with the uncovered ecoinvent inputs set to zero: the part of
    each score that no longer depends on ecoinvent."""


@dataclass(frozen=True)
class BackgroundSwap:
    system: AgbSystem

    def reference(self, direct: np.ndarray, full_scores: np.ndarray) -> np.ndarray:
        """Foreground scores with ecoinvent scores injected at the block boundary.
        Must equal ``full_scores[foreground]``: the check that the block method is exact."""
        return self._solve(direct, full_scores, ()).scores

    def swapped(
        self,
        direct: np.ndarray,
        full_scores: np.ndarray,
        lines: Sequence[ResolvedLine],
        bafu_scores: dict[str, np.ndarray],
        demand: np.ndarray | None = None,
    ) -> SwapResult:
        """``bafu_scores`` maps a BAFU process code to its ``(n_methods,)`` scores.
        ``demand`` (one value per activity) weights the usage of unmapped inputs;
        default one unit of every Agribalyse activity."""
        usable = tuple(line for line in lines if line.usable)
        return self._solve(direct, full_scores, usable, bafu_scores, demand)

    def _solve(
        self,
        direct: np.ndarray,
        full_scores: np.ndarray,
        lines: Sequence[ResolvedLine],
        bafu_scores: dict[str, np.ndarray] | None = None,
        demand: np.ndarray | None = None,
    ) -> SwapResult:
        foreground = self.system.foreground
        n, n_methods = self.system.n, direct.shape[1]
        local = np.full(n, -1, dtype=np.int64)
        local[foreground] = np.arange(len(foreground))
        is_foreground = local >= 0

        unit_score = np.array(full_scores, dtype=float, copy=True)  # s_j per outside row
        move_to = np.full(n, -1, dtype=np.int64)
        move_factor = np.ones(n)
        replaced = np.zeros(n, dtype=bool)
        for line in lines:
            j = int(line.replaced_position)
            replaced[j] = True
            amount = float(line.target_per_replaced or 0.0)
            if line.line.target_kind is TargetKind.BAFU:
                unit_score[j] = amount * bafu_scores[line.target_bafu_code]
            elif line.line.target_kind is TargetKind.DUMMY:
                unit_score[j] = 0.0
            else:
                move_to[j], move_factor[j] = int(line.target_position), amount

        block = self.system.technosphere[:, foreground].tocoo()
        row, col, value = block.row, foreground[block.col], block.data
        diagonal = row == col
        outside = ~is_foreground[row] | (replaced[row] & ~diagonal)
        moved = outside & (move_to[row] >= 0)
        self_target = moved & (move_to[row] == col)
        moved &= ~self_target
        # A dataset that would be replaced by its own consumer keeps its input:
        # inside the block as it is, from outside at its ecoinvent score.
        injected = outside & ~moved & ~(self_target & is_foreground[row])

        new_row = np.where(moved, move_to[row], row)
        new_value = np.where(moved, value * move_factor[row], value)
        keep = ~injected
        block_ff = sp.csc_matrix(
            (new_value[keep], (local[new_row[keep]], local[col[keep]])),
            shape=(len(foreground), len(foreground)),
        )
        boundary = sp.csr_matrix(
            (-value[injected], (row[injected], local[col[injected]])),
            shape=(n, len(foreground)),
        )
        rhs = direct[foreground] + np.asarray(boundary.T @ unit_score).reshape(-1, n_methods)
        uncovered_row = ~is_foreground & ~replaced
        covered_score = np.where(uncovered_row[:, None], 0.0, unit_score)
        rhs_covered = direct[foreground] + np.asarray(boundary.T @ covered_score).reshape(
            -1, n_methods
        )
        both = self.system.solver.solve_transposed(block_ff, np.hstack([rhs, rhs_covered]))
        scores, without_unmapped = both[:, :n_methods], both[:, n_methods:]

        # Uncovered inputs that the swapped system really calls: demand for one
        # unit of every reported dataset, through the swapped block.
        wanted = np.ones(len(foreground)) if demand is None else demand[foreground]
        called = np.asarray(boundary @ self.system.solver.solve(block_ff, wanted)).ravel()
        uncovered = injected & uncovered_row[row]
        unmapped = (
            pd.DataFrame(
                {
                    "position": row[uncovered],
                    "consumer": col[uncovered],
                    "amount": -value[uncovered],
                }
            )
            .groupby("position")
            .agg(n_consumers=("consumer", "nunique"), direct_amount=("amount", "sum"))
            .reset_index()
        )
        unmapped["usage"] = called[unmapped["position"].to_numpy(dtype=np.int64)]
        return SwapResult(
            scores=scores,
            unmapped_inputs=unmapped,
            n_self_targets=int(self_target.sum()),
            block=block_ff,
            boundary=boundary,
            unit_scores=unit_score,
            scores_without_unmapped=without_unmapped,
        )
