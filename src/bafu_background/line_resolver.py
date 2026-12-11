"""``LineResolver``: find both sides of a mapping line in our data.

Replaced side (a SimaPro name), in this order:

1. the Brightway code of the workbook, when it exists in the export;
2. an Agribalyse dataset with that product name (``... - Adapted from
   Ecoinvent U`` datasets are Agribalyse processes in the export);
3. ADEME's own name-to-ecoinvent table (``registry/ademe_technosphere_targets``);
4. the SimaPro naming rule (``SimaproFormResolver``) on the ecoinvent catalog.

Target side: a BAFU process by exact name and location, or an Agribalyse
dataset by product name. The amount of target per unit of replaced dataset is
ADEME's factor when the line has one, else the unit conversion.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from typing import ClassVar

import pandas as pd

from bafu_background.mapping_line import MappingLine, ResolvedLine, TargetKind
from bafu_background.unit_factor import UnitFactor


@dataclass(frozen=True)
class LineResolver:
    activities: pd.DataFrame
    """``AgbSystem.activities`` (position = row index)."""

    bafu_processes: pd.DataFrame
    """``code, name, location, unit`` of the BAFU processes."""

    foreground_database: str
    ademe_targets: pd.DataFrame
    """``source_name, target_name, target_reference_product, target_location``."""

    simapro_resolver: Callable[[str], tuple[str, str] | None]
    """SimaPro-form name -> ``(database, code)`` or ``None``."""

    unit_factor: UnitFactor

    _PROVENANCE: ClassVar[re.Pattern[str]] = re.compile(
        r"\s*-\s*(copied|adapted) from ecoinvent\s*(u)?\s*$", re.IGNORECASE
    )

    def resolve(self, lines: Sequence[MappingLine]) -> tuple[ResolvedLine, ...]:
        resolved: list[ResolvedLine] = []
        applied: dict[int, ResolvedLine] = {}
        for line in lines:
            one = self._resolve(line)
            earlier = applied.get(one.replaced_position) if one.usable else None
            if earlier is not None:
                one = replace(
                    one,
                    status=ResolvedLine.DUPLICATE
                    if self._same_replacement(one, earlier)
                    else ResolvedLine.CONFLICT,
                    earlier_line=earlier.line.line,
                )
            elif one.usable:
                applied[int(one.replaced_position)] = one
            resolved.append(one)
        return tuple(resolved)

    @staticmethod
    def _same_replacement(one: ResolvedLine, other: ResolvedLine) -> bool:
        return (
            one.target_position == other.target_position
            and one.target_bafu_code == other.target_bafu_code
            and math.isclose(
                one.target_per_replaced or 0.0, other.target_per_replaced or 0.0, rel_tol=1e-6
            )
        )

    def _resolve(self, line: MappingLine) -> ResolvedLine:
        position, status = self._replaced(line)
        if position is None:
            return ResolvedLine(line=line, status=status)
        if line.target_kind is TargetKind.DUMMY:
            return ResolvedLine(
                line=line,
                status=ResolvedLine.OK,
                replaced_position=position,
                target_per_replaced=0.0,
            )
        replaced_unit = str(self.activities.at[position, "unit"])
        if line.target_kind is TargetKind.BAFU:
            key = (self._key(line.target_name), line.target_location or "")
            hit = self._bafu.get(key)
            if hit is None:
                return ResolvedLine(
                    line=line, status=ResolvedLine.TARGET_UNRESOLVED, replaced_position=position
                )
            code, target_unit = hit
            amount = self._amount(line, replaced_unit, target_unit)
            return ResolvedLine(
                line=line,
                status=ResolvedLine.OK if amount is not None else ResolvedLine.UNIT_UNEXPLAINED,
                replaced_position=position,
                target_bafu_code=code,
                target_per_replaced=amount,
            )
        targets = self._agribalyse(line.target_name)
        if len(targets) != 1 or targets[0] == position:
            return ResolvedLine(
                line=line, status=ResolvedLine.TARGET_UNRESOLVED, replaced_position=position
            )
        target_unit = str(self.activities.at[targets[0], "unit"])
        amount = self._amount(line, replaced_unit, target_unit)
        return ResolvedLine(
            line=line,
            status=ResolvedLine.OK if amount is not None else ResolvedLine.UNIT_UNEXPLAINED,
            replaced_position=position,
            target_position=targets[0],
            target_per_replaced=amount,
        )

    def _amount(self, line: MappingLine, replaced_unit: str, target_unit: str) -> float | None:
        """Units of target per unit of replaced dataset."""
        if line.replaced_per_target is None:
            return self.unit_factor.between(replaced_unit, target_unit)
        # ADEME's factor is "replaced units per target unit", the target being
        # counted in ``factor_unit``; bring that to the unit our data uses.
        spelling = self.unit_factor.between(line.factor_unit or target_unit, target_unit)
        if spelling is None:
            return None
        return spelling / line.replaced_per_target

    def _replaced(self, line: MappingLine) -> tuple[int | None, str]:
        if line.replaced_code:
            database, code = line.replaced_code.split("::", 1)
            position = self._by_code.get((database, code))
            if position is not None:
                return position, ResolvedLine.OK
        key = self._key(line.replaced_name)
        in_agribalyse = self._agribalyse(line.replaced_name)
        if len(in_agribalyse) == 1:
            return in_agribalyse[0], ResolvedLine.OK
        if len(in_agribalyse) > 1:
            return None, ResolvedLine.REPLACED_AMBIGUOUS
        by_ademe = self._ademe.get(key, ())
        if len(by_ademe) == 1:
            return by_ademe[0], ResolvedLine.OK
        if len(by_ademe) > 1:
            return None, ResolvedLine.REPLACED_AMBIGUOUS
        ref = self.simapro_resolver(line.replaced_name)
        if ref is not None and ref in self._by_code:
            return self._by_code[ref], ResolvedLine.OK
        return None, ResolvedLine.REPLACED_UNRESOLVED

    @classmethod
    def _key(cls, name: str | None) -> str:
        """Lower-case name without the provenance suffix and the trailing ``U``."""
        text = cls._PROVENANCE.sub("", " ".join(str(name or "").split()))
        text = re.sub(r"\s+u$", "", text, flags=re.IGNORECASE)
        return text.strip().lower()

    @cached_property
    def _by_code(self) -> dict[tuple[str, str], int]:
        frame = self.activities
        return {
            (d, c): i for i, (d, c) in enumerate(zip(frame["database"], frame["code"], strict=True))
        }

    def _agribalyse(self, name: str | None) -> tuple[int, ...]:
        """Agribalyse activities named ``name``: by product name, and only when no
        product carries it by process name. ADEME's workbooks use either
        (``Rapeseed, grain, ...`` and ``Rapeseed grain, ...``), and one process
        name can be shared by several products."""
        key = self._key(name)
        by_product, by_process = self._agb_index
        return by_product.get(key) or by_process.get(key, ())

    @cached_property
    def _agb_index(self) -> tuple[dict[str, tuple[int, ...]], dict[str, tuple[int, ...]]]:
        by_product: dict[str, set[int]] = defaultdict(set)
        by_process: dict[str, set[int]] = defaultdict(set)
        frame = self.activities
        for i, (database, product, name) in enumerate(
            zip(frame["database"], frame["reference_product"], frame["name"], strict=True)
        ):
            if database == self.foreground_database:
                by_product[self._key(product)].add(i)
                by_process[self._key(name)].add(i)
        return (
            {key: tuple(sorted(found)) for key, found in by_product.items()},
            {key: tuple(sorted(found)) for key, found in by_process.items()},
        )

    @cached_property
    def _ademe(self) -> dict[str, tuple[int, ...]]:
        frame = self.activities
        ecoinvent = {
            (n, p, loc): i
            for i, (d, n, p, loc) in enumerate(
                zip(
                    frame["database"],
                    frame["name"],
                    frame["reference_product"],
                    frame["location"],
                    strict=True,
                )
            )
            if d != self.foreground_database
        }
        index: dict[str, set[int]] = defaultdict(set)
        forced_index: dict[str, set[int]] = defaultdict(set)
        targets = self.ademe_targets
        forced = targets["forced"] if "forced" in targets.columns else [False] * len(targets)
        for source, name, product, location, is_forced in zip(
            targets["source_name"],
            targets["target_name"],
            targets["target_reference_product"],
            targets["target_location"],
            forced,
            strict=True,
        ):
            position = ecoinvent.get((name, product, location))
            if position is not None:
                (forced_index if is_forced else index)[self._key(source)].add(position)
        # A forced row is the link the pipeline actually uses for that name.
        index.update(forced_index)
        return {key: tuple(sorted(found)) for key, found in index.items()}

    @cached_property
    def _bafu(self) -> dict[tuple[str, str], tuple[str, str]]:
        frame = self.bafu_processes
        return {
            (self._key(name), str(location or "")): (str(code), str(unit))
            for code, name, location, unit in zip(
                frame["code"], frame["name"], frame["location"], frame["unit"], strict=True
            )
        }
