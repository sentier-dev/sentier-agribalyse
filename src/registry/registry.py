"""Loaded ``MappingRegistry`` — the read API consumed by every matcher.

Construction::

    reg = MappingRegistry.load(settings)

The registry holds DataFrames in memory and lazily builds indexes on
first access. Indexes are ``cached_property`` on the index classes, so a
second matcher reuses the same index instance.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

import pandas as pd

from config import Settings
from registry.indexes import (
    CasIndex,
    TieredNameBucketIndex,
    UnitConverter,
    UnmatchableIndex,
)


@dataclass(frozen=True)
class MappingRegistry:
    """Loaded view of the ``registry/*.parquet`` files."""

    settings: Settings
    mappings_biosphere: pd.DataFrame
    mappings_technosphere: pd.DataFrame
    unmatchable: pd.DataFrame
    unit_conversions: pd.DataFrame
    unit_aliases: pd.DataFrame
    context_normalisation: pd.DataFrame
    deletions: pd.DataFrame
    edge_label_corrections: pd.DataFrame
    target_index_ef: pd.DataFrame
    ademe_technosphere_targets: pd.DataFrame = field(default_factory=pd.DataFrame)
    meta: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------
    # Construction.

    @classmethod
    def load(cls, settings: Settings) -> MappingRegistry:
        p = settings.paths

        def _read_or_empty(path) -> pd.DataFrame:
            return pd.read_parquet(path) if path.exists() else pd.DataFrame()

        meta: dict[str, Any] = {}
        if p.registry_meta.exists():
            meta = json.loads(p.registry_meta.read_text())

        return cls(
            settings=settings,
            mappings_biosphere=_read_or_empty(p.registry_mappings_biosphere),
            mappings_technosphere=_read_or_empty(p.registry_mappings_technosphere),
            unmatchable=_read_or_empty(p.registry_unmatchable),
            unit_conversions=_read_or_empty(p.registry_unit_conversions),
            unit_aliases=_read_or_empty(p.registry_unit_aliases),
            context_normalisation=_read_or_empty(p.registry_context_normalisation),
            deletions=_read_or_empty(p.registry_deletions),
            edge_label_corrections=_read_or_empty(p.registry_edge_label_corrections),
            target_index_ef=_read_or_empty(p.registry_target_index_ef),
            ademe_technosphere_targets=_read_or_empty(p.registry_ademe_technosphere_targets),
            meta=meta,
        )

    # ------------------------------------------------------------------
    # ADEME W/EI technosphere targets (licensed-local, optional).

    def ademe_replace_migrations(self, forced: bool = False) -> list[dict[str, Any]]:
        """Render the ADEME targets as randonneur ``replace`` entries.

        ``forced=False`` (default): the gap set, applied to edges no name
        pass could link (pass 5b). ``forced=True``: the targets that must
        win over a name that links on its own, i.e. EVEA's wrong-geography
        list (``ForcedTargetsTransform``, before the names are restored). Empty list when the registry was built without the
        licensed W/EI-derived datapackage — the matcher then skips the pass.
        """
        if self.ademe_technosphere_targets.empty:
            return []
        df = self.ademe_technosphere_targets
        is_forced = (
            df["forced"].fillna(False).astype(bool)
            if "forced" in df.columns
            else pd.Series(False, index=df.index)
        )
        return [
            {
                "source": {"name": str(r.source_name)},
                "target": {
                    "name": str(r.target_name),
                    "reference product": str(r.target_reference_product),
                    "location": str(r.target_location),
                },
                "comment": str(r.comment),
            }
            for r in df[is_forced == forced].itertuples(index=False)
        ]

    # ------------------------------------------------------------------
    # Indexes (lazy).

    @cached_property
    def biosphere_index(self) -> TieredNameBucketIndex:
        return TieredNameBucketIndex(df=self.mappings_biosphere)

    @cached_property
    def technosphere_index(self) -> TieredNameBucketIndex:
        return TieredNameBucketIndex(df=self.mappings_technosphere)

    @cached_property
    def biosphere_cas_index(self) -> CasIndex:
        return CasIndex(df=self.mappings_biosphere)

    @cached_property
    def unit_converter(self) -> UnitConverter:
        return UnitConverter(
            conversions_df=self.unit_conversions,
            aliases_df=self.unit_aliases,
        )

    @cached_property
    def unmatchable_index(self) -> UnmatchableIndex:
        return UnmatchableIndex(df=self.unmatchable)

    # ------------------------------------------------------------------
    # Convenience accessors used by exporters.

    @property
    def total_biosphere_mappings(self) -> int:
        return len(self.mappings_biosphere)

    @property
    def total_technosphere_mappings(self) -> int:
        return len(self.mappings_technosphere)
