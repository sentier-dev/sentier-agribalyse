"""``AdaptedRebuilder`` — rebuild ADEME's adapted datasets from the user's ecoinvent.

The published CSV does not hold the ``… - Adapted from Ecoinvent U``
blocks: they are ecoinvent datasets with a few values changed. What ships
is one recipe per dataset (``AdaptedRecipes``). The recipes reach the
pipeline in two steps:

1. ``AgribalyseCsvSource`` renders them as process blocks holding ADEME's
   own lines and appends them to the decompressed CSV, so they are parsed,
   named and linked like any block of the export.
2. This transform completes each of those datasets with the exchanges
   ADEME left unchanged, read from the user's ecoinvent snapshot: every
   exchange of the source activity except the ones the recipe removes.
   An exchange the recipe *repoints* is already in the dataset as a
   placeholder line with the new provider; it gets its amount here.

An input that is itself a stripped unit copy goes to its rebuilt twin
(``UnitCopyRebuilder``), and one whose SimaPro name is shared with another
activity follows the block the library holds (``SimaproNameCollisions``),
as for the rebuilt unit copies.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from typing import Any, ClassVar

import pandas as pd

from config import Settings
from core.logging import Logging
from matching.ecoinvent_catalog import EcoinventActivityRef, EcoinventCatalog
from matching.simapro_form_resolver import SimaproFormResolver
from matching.simapro_name_collisions import SimaproNameCollisions
from scoring.ecoinvent_exchanges import EcoinventExchangesIngester
from transforms.adapted_recipes import (
    ActivityIdentity,
    AdaptedBlockRenderer,
    AdaptedRecipe,
    AdaptedRecipes,
    SourceRow,
)

Key = tuple[str, str]
RowKey = tuple[str, int]


class AdaptedRecipeError(RuntimeError):
    """A recipe does not fit the ecoinvent snapshot it is applied to."""


@dataclass(frozen=True)
class AdaptedRebuilder:
    settings: Settings
    catalog: EcoinventCatalog

    BIOSPHERE: ClassVar[str] = "biosphere"
    PRODUCTION: ClassVar[str] = "production"

    @property
    def _log(self) -> Any:
        return Logging.get(__name__)

    # ── public API ───────────────────────────────────────────────────────

    def apply(self, sp, redirects: dict[Key, Key] | None = None) -> dict[str, int]:
        """Complete the adapted datasets of ``sp.data``. Returns the stage stats.

        ``redirects`` maps an ecoinvent activity to its rebuilt unit copy.
        """
        recipes = AdaptedRecipes.load(self.settings.paths.adapted_processes_json)
        stats = {
            "recipes": len(recipes.recipes),
            "not_rebuilt_listed": len(recipes.not_rebuilt),
            "rebuilt": 0,
            "mixes": 0,
            "shells_deleted": 0,
            "exchanges_from_ecoinvent": 0,
            "repointed": 0,
            "copied": 0,
            "substituted": 0,
            "removed": 0,
            "inputs_to_rebuilt_unit_copy": 0,
            "inputs_to_shared_name_block": 0,
        }
        exchanges_path = self.settings.paths.ecoinvent_exchanges_parquet
        if not recipes.recipes or not exchanges_path.exists():
            return stats
        agb_db = self.settings.resolved_agribalyse_db_name
        processes = {
            str(ds.get("code")): ds
            for ds in sp.data
            if ds.get("database") == agb_db and ds.get("type") != "product"
        }
        sources = {
            recipe.identifier: self._code(recipe.source)
            for recipe in recipes.recipes
            if recipe.source is not None
        }
        frame = EcoinventExchangesIngester._normalise_waste_signs(pd.read_parquet(exchanges_path))
        frame = frame[
            (frame["output_database"] == self._ei_db)
            & frame["output_code"].isin(set(sources.values()))
        ]
        by_code = {str(code): rows for code, rows in frame.groupby("output_code", sort=False)}
        stand_ins = self._stand_ins(frame)
        problems: list[str] = []
        for recipe in recipes.recipes:
            dataset = processes.get(recipe.identifier)
            if recipe.source is None:
                # Nothing to take from ecoinvent: a mix of other datasets, or a
                # shell the pipeline has already deleted (AGB 4.0).
                stats["mixes" if dataset is not None else "shells_deleted"] += 1
                continue
            if dataset is None:
                problems.append(f"{recipe.name}: its block is not in the parsed CSV")
                continue
            rows = by_code.get(sources[recipe.identifier])
            if rows is None:
                problems.append(f"{recipe.name}: source activity has no exchange in the snapshot")
                continue
            problems += self._complete(dataset, recipe, rows, redirects or {}, stand_ins, stats)
            stats["rebuilt"] += 1
        if problems:
            raise AdaptedRecipeError(
                f"{len(problems)} adapted-dataset recipe(s) do not fit this ecoinvent snapshot "
                f"({self._ei_db}). First ones: " + "; ".join(problems[:5])
            )
        self._log.info("transforms.adapted.rebuilt", **stats)
        return stats

    # ── internals ────────────────────────────────────────────────────────

    @property
    def _ei_db(self) -> str:
        return self.settings.ecoinvent_db_name

    @cached_property
    def _by_identity(self) -> dict[ActivityIdentity, EcoinventActivityRef]:
        return {
            ActivityIdentity(
                name=a.name, reference_product=a.reference_product, location=a.location
            ): a
            for a in self.catalog.activities
            if a.db == self._ei_db
        }

    def _code(self, identity: ActivityIdentity) -> str:
        ref = self._by_identity.get(identity)
        if ref is None:
            raise AdaptedRecipeError(
                f"ecoinvent activity not found in the catalog: {identity.name!r}, "
                f"{identity.reference_product!r}, {identity.location!r}"
            )
        return ref.code

    def _stand_ins(self, frame: pd.DataFrame) -> dict[str, str]:
        """Input activity → the activity SimaPro files under the same name."""
        resolver = SimaproFormResolver(catalog=self.catalog, ei_db=self._ei_db)
        collisions = SimaproNameCollisions(
            resolver=resolver, edge_labels_path=self.settings.paths.edge_label_corrections_json
        )
        activities = {a.code: a for a in self.catalog.activities if a.db == self._ei_db}
        found: dict[str, str] = {}
        for code in frame.loc[frame["type"] != self.BIOSPHERE, "input_code"].unique():
            activity = activities.get(str(code))
            other = collisions.stand_in(activity) if activity is not None else None
            if other is not None:
                found[str(code)] = other.code
        return found

    def _row_key(self, row: SourceRow) -> RowKey:
        code = row.flow if row.activity is None else self._code(row.activity)
        return (str(code), row.occurrence)

    @staticmethod
    def _numbered(rows: pd.DataFrame) -> list[tuple[RowKey, Any]]:
        """Each exchange with its ``(input code, occurrence)`` key: among the
        exchanges of one kind with the same input, the rank by ascending amount."""
        numbered: list[tuple[RowKey, Any]] = []
        for is_biosphere in (False, True):
            seen: dict[str, int] = {}
            kind = [
                row
                for row in rows.itertuples(index=False)
                if row.type != AdaptedRebuilder.PRODUCTION
                and (row.type == AdaptedRebuilder.BIOSPHERE) == is_biosphere
            ]
            for row in sorted(kind, key=lambda r: (str(r.input_code), float(r.amount))):
                code = str(row.input_code)
                numbered.append(((code, seen.get(code, 0)), row))
                seen[code] = seen.get(code, 0) + 1
        return numbered

    def _complete(
        self,
        dataset: dict,
        recipe: AdaptedRecipe,
        rows: pd.DataFrame,
        redirects: dict[Key, Key],
        stand_ins: dict[str, str],
        stats: dict[str, int],
    ) -> list[str]:
        production = [
            float(r.amount) for r in rows.itertuples(index=False) if r.type == "production"
        ]
        factor = (
            recipe.scale * recipe.amount / (production[0] if production and production[0] else 1.0)
        )
        remove = {self._row_key(row) for row in recipe.remove}
        repoint = {
            self._row_key(r.row): index for index, r in enumerate(recipe.repoint) if not r.copy
        }
        substitute = {self._row_key(sub.row): sub for sub in recipe.substitute}
        copies: dict[RowKey, list[int]] = {}
        for index, r in enumerate(recipe.repoint):
            if r.copy:
                copies.setdefault(self._row_key(r.row), []).append(index)
        placeholders = self._placeholders(dataset, recipe)
        if placeholders is None:
            return [f"{recipe.name}: its product line is not in the parsed block"]
        added: list[dict] = []
        for key, row in self._numbered(rows):
            amount = float(row.amount) * factor
            for index in copies.pop(key, ()):
                if not self._fill(placeholders, recipe, index, amount):
                    return [f"{recipe.name}: copied line {index} is not in the parsed block"]
                stats["copied"] += 1
            if key in remove:
                remove.discard(key)
                stats["removed"] += 1
                continue
            if key in repoint:
                index = repoint.pop(key)
                if not self._fill(placeholders, recipe, index, amount):
                    return [f"{recipe.name}: repointed line {index} is not in the parsed block"]
                stats["repointed"] += 1
                continue
            if key in substitute:
                sub = substitute.pop(key)
                code = str(row.input_code) if sub.activity is None else self._code(sub.activity)
                if sub.amount is not None:
                    amount = sub.amount * recipe.amount
                target = self._target(self._ei_db, code, redirects, stand_ins, stats)
                added.append({"type": str(row.type), "amount": amount, "input": target})
                stats["substituted"] += 1
                continue
            if row.type == self.BIOSPHERE:
                target = (str(row.input_database), str(row.input_code))
            else:
                target = self._target(
                    str(row.input_database), str(row.input_code), redirects, stand_ins, stats
                )
            added.append({"type": str(row.type), "amount": amount, "input": target})
        if remove or repoint or copies or substitute:
            missing = len(remove) + len(repoint) + len(copies) + len(substitute)
            return [f"{recipe.name}: {missing} exchange(s) of the recipe are not in the source"]
        dataset["exchanges"] = [*dataset.get("exchanges", ()), *added]
        dataset.setdefault("tags", {})["rebuilt_from"] = (
            f"{self._ei_db}:{self._code(recipe.source)}" if recipe.source else ""
        )
        stats["exchanges_from_ecoinvent"] += len(added)
        return []

    @staticmethod
    def _placeholders(dataset: dict, recipe: AdaptedRecipe) -> dict[int, dict] | None:
        """Repoint index → the parsed exchange of its placeholder line.

        A placeholder is found by its line number, counted from the block's
        product line (``AdaptedBlockRenderer.placeholder_offsets``).
        """
        offsets = AdaptedBlockRenderer().placeholder_offsets(recipe)
        if not offsets:
            return {}
        by_line = {exc.get("line_no"): exc for exc in dataset.get("exchanges", ())}
        product = [
            exc.get("line_no")
            for exc in dataset.get("exchanges", ())
            if exc.get("name") == recipe.name and exc.get("line_no") is not None
        ]
        if not product:
            return None
        base = min(product)
        return {
            index: by_line[base + offset]
            for index, offset in offsets.items()
            if base + offset in by_line
        }

    @staticmethod
    def _fill(
        placeholders: dict[int, dict], recipe: AdaptedRecipe, index: int, amount: float
    ) -> bool:
        """Give the placeholder line of repoint ``index`` its amount."""
        placeholder = placeholders.pop(index, None)
        if placeholder is None:
            return False
        # The placeholder was written with amount 1, so whatever the pipeline
        # did to it since (unit normalisation, sign) is the factor to keep.
        value = float(placeholder["amount"]) * amount * recipe.repoint[index].multiplier
        placeholder["amount"] = value
        placeholder["loc"] = value
        if "comment" in placeholder:
            placeholder["comment"] = ""
        return True

    def _target(
        self,
        input_db: str,
        input_code: str,
        redirects: dict[Key, Key],
        stand_ins: dict[str, str],
        stats: dict[str, int],
    ) -> Key:
        key = (input_db, input_code)
        if key in redirects:
            stats["inputs_to_rebuilt_unit_copy"] += 1
            return redirects[key]
        if input_db == self._ei_db and input_code in stand_ins:
            stats["inputs_to_shared_name_block"] += 1
            return (input_db, stand_ins[input_code])
        return key
