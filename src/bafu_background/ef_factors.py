"""``EfFactorTable``: sentier-methods EF 3.1 factors for the Agribalyse export.

The export's elementary flows are ecoinvent flows (bridged to EF 3.1 by the
``ecoinvent-3.11-biosphere -> ef-3.1`` package of sentier-mappings) or EF
flows already. Scoring both backgrounds with the same factor table is what
makes the two results comparable; the export's own EF methods (ADEME's SimaPro
method file) are not used here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import ClassVar

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class EfFactorTable:
    flows: pd.DataFrame
    """Export flows with their EF 3.1 code: ``bioflow_id, database, ef_code,
    conversion`` (EF units per unit of the export's flow)."""

    factors: pd.DataFrame
    """``method_id, flow_code, factor`` (sentier-methods, EF flow codes)."""

    EF_DATABASE: ClassVar[str] = "ef"

    @classmethod
    def build(
        cls,
        biosphere: pd.DataFrame,
        bridge: Mapping[str, tuple[str, float]],
        factors: pd.DataFrame,
    ) -> EfFactorTable:
        """``biosphere`` is the export's ``metadata/biosphere.parquet``; ``bridge``
        maps an ecoinvent elementary flow code to its EF 3.1 flow code and the
        EF units per ecoinvent unit."""
        frame = biosphere[["bioflow_id", "database", "code", "is_synthetic_correction"]].copy()
        is_ef = frame["database"] == cls.EF_DATABASE
        bridged = frame["code"].map({code: target for code, (target, _) in bridge.items()})
        conversion = frame["code"].map({code: factor for code, (_, factor) in bridge.items()})
        frame["ef_code"] = bridged.where(~is_ef, frame["code"])
        frame["conversion"] = conversion.where(~is_ef, 1.0).fillna(1.0)
        # Correction flows carry ADEME's method adjustments, not a physical flow.
        frame.loc[frame["is_synthetic_correction"].astype(bool), "ef_code"] = None
        summed = factors.groupby(["method_id", "flow_code"], as_index=False)["factor"].sum()
        return cls(flows=frame[["bioflow_id", "database", "ef_code", "conversion"]], factors=summed)

    def matrix(self, bioflow_ids: np.ndarray, method_ids: Sequence[str]) -> np.ndarray:
        """``(len(bioflow_ids), len(method_ids))`` factors; 0 where a flow has none."""
        by_flow = self.flows.set_index("bioflow_id")
        codes = pd.Series(bioflow_ids).map(by_flow["ef_code"])
        conversion = pd.Series(bioflow_ids).map(by_flow["conversion"]).fillna(1.0).to_numpy()
        out = np.zeros((len(bioflow_ids), len(method_ids)))
        for column, method_id in enumerate(method_ids):
            of_method = self.factors[self.factors["method_id"] == method_id]
            by_code = of_method.set_index("flow_code")["factor"]
            out[:, column] = codes.map(by_code).fillna(0.0).to_numpy() * conversion
        return out

    def coverage(self) -> pd.DataFrame:
        """Per flow database: flows, flows with an EF code, flows with any factor."""
        characterised = set(self.factors["flow_code"])
        frame = self.flows.assign(
            has_ef_code=self.flows["ef_code"].notna(),
            has_factor=self.flows["ef_code"].isin(characterised),
        )
        return (
            frame.groupby("database")
            .agg(
                flows=("bioflow_id", "size"),
                with_ef_code=("has_ef_code", "sum"),
                with_factor=("has_factor", "sum"),
            )
            .reset_index()
        )
