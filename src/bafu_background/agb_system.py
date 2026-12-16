"""``AgbSystem``: the linked Agribalyse x ecoinvent system of ``bw_package/``.

Loads the datapackages ``dds-build-bw-package`` wrote through stock
``bw2calc`` and re-orders the technosphere so that row ``i`` and column ``i``
both belong to activity ``i`` of ``activities``. ``technosphere[i, j]`` is then
the amount of activity ``i``'s product in activity ``j`` (inputs negative,
production on the diagonal).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import numpy as np
import pandas as pd
from scipy import sparse as sp

from bafu_background.linear_solver import LinearSolver


@dataclass(frozen=True)
class AgbSystem:
    activities: pd.DataFrame
    """One row per activity, in matrix order: ``col_id, database, code, name,
    unit, location, reference_product``."""

    technosphere: sp.csc_matrix
    biosphere: sp.csr_matrix
    """Rows in the order of ``bioflow_ids``, columns in activity order."""

    bioflow_ids: np.ndarray
    foreground_database: str
    solver: LinearSolver

    ACTIVITY_COLUMNS: ClassVar[tuple[str, ...]] = (
        "col_id",
        "database",
        "code",
        "name",
        "unit",
        "location",
        "reference_product",
    )

    @classmethod
    def load(
        cls, package_dir: Path, foreground_database: str, solver: LinearSolver | None = None
    ) -> AgbSystem:
        import bw2calc as bc
        import bw_processing as bwp

        package_dir = Path(package_dir)
        metadata = package_dir / "metadata"
        if not (metadata / "activities.parquet").exists():
            raise FileNotFoundError(
                f"{package_dir} holds no Brightway export. Run `dds-build-bw-package` first."
            )
        activities = pd.read_parquet(metadata / "activities.parquet")
        methods = json.loads((metadata / "methods.json").read_text())["methods"]
        inventory = bwp.load_datapackage(
            bwp.generic_directory_filesystem(dirpath=package_dir / "inventory")
        )
        any_method = bwp.load_datapackage(
            bwp.generic_directory_filesystem(dirpath=package_dir / methods[0]["path"])
        )
        demand = {int(activities["production_product_id"].iloc[0]): 1.0}
        lca = bc.LCA(demand, data_objs=[inventory, any_method])
        lca.load_lci_data()
        rows = np.fromiter(
            (lca.dicts.product[int(i)] for i in activities["production_product_id"]),
            dtype=np.int64,
            count=len(activities),
        )
        cols = np.fromiter(
            (lca.dicts.activity[int(i)] for i in activities["col_id"]),
            dtype=np.int64,
            count=len(activities),
        )
        technosphere = lca.technosphere_matrix.tocsr()[rows].tocsc()[:, cols].tocsc()
        biosphere = lca.biosphere_matrix.tocsc()[:, cols].tocsr()
        flow_at = {position: flow for flow, position in lca.dicts.biosphere.items()}
        bioflow_ids = np.fromiter(
            (flow_at[i] for i in range(biosphere.shape[0])), dtype=np.int64, count=len(flow_at)
        )
        return cls(
            activities=activities[list(cls.ACTIVITY_COLUMNS)].reset_index(drop=True),
            technosphere=technosphere,
            biosphere=biosphere,
            bioflow_ids=bioflow_ids,
            foreground_database=foreground_database,
            solver=solver or LinearSolver(),
        )

    @property
    def n(self) -> int:
        return self.technosphere.shape[0]

    @property
    def foreground(self) -> np.ndarray:
        """Positions of the Agribalyse activities."""
        return np.flatnonzero((self.activities["database"] == self.foreground_database).to_numpy())

    @property
    def background(self) -> np.ndarray:
        return np.flatnonzero((self.activities["database"] != self.foreground_database).to_numpy())

    def direct_impacts(self, factors: np.ndarray) -> np.ndarray:
        """Impact of each activity's own elementary flows. ``factors`` is
        ``(n_bioflows, n_methods)`` in ``bioflow_ids`` order."""
        return np.asarray(self.biosphere.T @ factors)

    def scores(self, factors: np.ndarray) -> np.ndarray:
        """Cradle-to-gate score per unit of every activity: one adjoint solve."""
        return self.solver.solve_transposed(self.technosphere, self.direct_impacts(factors))

    def total_output(self, demand: np.ndarray) -> np.ndarray:
        """Output of every activity needed to supply ``demand`` (one forward solve)."""
        return self.solver.solve(self.technosphere, demand)
