"""``LinearSolver``: sparse solves with a residual check.

pypardiso when installed (the Agribalyse matrix has zero diagonals SuperLU
rejects), scipy's SuperLU otherwise. pypardiso returns garbage silently on a
singular system, so every solve is verified by its residual.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import sparse as sp
from scipy.sparse.linalg import splu


@dataclass(frozen=True)
class LinearSolver:
    residual_tolerance: float = 1e-8

    def solve(self, matrix: sp.spmatrix, rhs: np.ndarray) -> np.ndarray:
        rhs = np.asarray(rhs, dtype=float)
        flat = rhs.ndim == 1
        dense = rhs.reshape(-1, 1) if flat else rhs
        solution = self._solve(matrix.tocsr(), dense)
        self._check(matrix, solution, dense)
        return solution[:, 0] if flat else solution

    def solve_transposed(self, matrix: sp.spmatrix, rhs: np.ndarray) -> np.ndarray:
        return self.solve(matrix.T, rhs)

    @staticmethod
    def _solve(matrix: sp.csr_matrix, rhs: np.ndarray) -> np.ndarray:
        try:
            import pypardiso
        except ImportError:
            pypardiso = None
        spsolve = getattr(pypardiso, "spsolve", None)
        if spsolve is None:
            try:
                return np.asarray(splu(matrix.tocsc()).solve(rhs)).reshape(rhs.shape)
            except RuntimeError as exc:  # "Factor is exactly singular"
                raise RuntimeError(f"linear solve failed: {exc}") from exc
        return np.asarray(spsolve(matrix, rhs)).reshape(rhs.shape)

    def _check(self, matrix: sp.spmatrix, solution: np.ndarray, rhs: np.ndarray) -> None:
        # Backward error: scores of 1e10 next to direct impacts of 1e2 are normal
        # here (infrastructure datasets), so the right-hand side alone is no scale.
        size = abs(matrix).sum(axis=1).max() * np.abs(solution).max(axis=0)
        scale = np.maximum(np.linalg.norm(rhs, axis=0) + size, np.finfo(float).tiny)
        residual = np.linalg.norm(matrix @ solution - rhs, axis=0) / scale
        worst = int(residual.argmax())
        if not np.isfinite(residual[worst]) or residual[worst] > self.residual_tolerance:
            raise RuntimeError(
                f"linear solve residual {residual[worst]:.3g} exceeds "
                f"{self.residual_tolerance:g} (right-hand side {worst})"
            )
