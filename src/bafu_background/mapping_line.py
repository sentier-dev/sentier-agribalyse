"""``MappingLine``: one line of ADEME's AGB x BAFU mapping workbooks.

A line says which dataset replaces a dataset Agribalyse uses today: a BAFU
process, another Agribalyse dataset, or nothing (``Dummy``).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class TargetKind(StrEnum):
    BAFU = "bafu"
    AGRIBALYSE = "agribalyse"
    DUMMY = "dummy"


@dataclass(frozen=True)
class MappingLine:
    source_file: str
    """``non_agri`` or ``agri``: which of the two workbooks the line is from."""

    line: int
    """1-based row in the worksheet."""

    replaced_name: str
    """SimaPro name of the dataset that is replaced."""

    replaced_code: str | None
    """``<database>::<code>`` when the workbook gives one."""

    target_kind: TargetKind
    target_name: str | None
    target_location: str | None

    factor_unit: str | None
    """Unit of the target that ``replaced_per_target`` is expressed in."""

    replaced_per_target: float | None
    """ADEME's conversion factor: units of the replaced dataset per unit of the
    target (2.86 kg ammonium nitrate per kg N). ``None`` when the two datasets
    are in the same quantity and only the unit spelling can differ."""

    tech_grade: str | None
    geo_grade: str | None
    comment: str | None


@dataclass(frozen=True)
class ResolvedLine:
    """A mapping line with both sides found in our data (or the reason why not)."""

    line: MappingLine
    status: str
    replaced_position: int | None = None
    target_position: int | None = None
    target_bafu_code: str | None = None
    target_per_replaced: float | None = None
    """Units of target that stand for one unit of the replaced dataset."""

    earlier_line: int | None = None
    """Row of the line already applied to the same dataset of our system."""

    OK = "ok"
    REPLACED_UNRESOLVED = "replaced_unresolved"
    REPLACED_AMBIGUOUS = "replaced_ambiguous"
    TARGET_UNRESOLVED = "target_unresolved"
    UNIT_UNEXPLAINED = "unit_unexplained"
    DUPLICATE = "duplicate_of_earlier_line"
    """Same dataset of our system as an earlier line, and the same replacement."""
    CONFLICT = "other_replacement_than_earlier_line"
    """Same dataset of our system as an earlier line, but another replacement:
    the earlier line is applied, this one is not."""

    @property
    def usable(self) -> bool:
        return self.status == self.OK
