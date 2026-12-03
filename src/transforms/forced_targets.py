"""``ForcedTargetsTransform`` — link listed ecoinvent copies to the dataset
they really hold, before any name-based step can link them to their namesake.

EVEA's wrong-geography list of 2026-11-26: 49 "Copied from Ecoinvent" LCIs
carry, under their name, the inventory of another geography (``Biowaste
{RoW}`` holds the {IN} market). ADEME's published results are computed with
that content, and EVEA asked that the database without ecoinvent link these
names to the dataset the library really holds. The targets live in the
REGISTRY (``ademe_technosphere_targets`` rows with ``forced``), derived
licensed-locally by ``scripts/derive_40_ademe_targets.py``.

Must run AFTER ``EdgeLabelCorrector`` (deletions done, names still in SimaPro
form) and BEFORE ``RestoreSimaproNamesTransform``, which would otherwise
rewrite the SimaPro name into the namesake's activity / location / product.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import randonneur as rn

from registry import MappingRegistry


@dataclass(frozen=True)
class ForcedTargetsTransform:
    registry: MappingRegistry

    def apply(self, sp: Any) -> dict[str, int]:
        migrations = self.registry.ademe_replace_migrations(forced=True)
        if not migrations:
            return {"forced_targets": 0, "edges_rewritten": 0}
        sources = {m["source"]["name"] for m in migrations}
        n_edges = sum(
            1
            for ds in sp.data
            for exc in ds.get("exchanges", [])
            if not exc.get("input") and exc.get("name") in sources
        )
        sp.data = rn.migrate_edges(
            graph=sp.data,
            migrations={"replace": migrations},
            config=rn.MigrationConfig(
                edges_label="exchanges",
                edge_filter=lambda x: not x.get("input"),
            ),
        )
        return {"forced_targets": len(migrations), "edges_rewritten": n_edges}
