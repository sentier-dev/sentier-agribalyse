"""Readers for ADEME's two mapping workbooks (layout of 2026-12-02).

* non-agricultural: two header rows; A replaced name, C BAFU process name,
  F geography, E / G grades, I unit of the BAFU process, J conversion factor.
* agricultural: one header row; A replaced name, B Brightway code, C database
  (``Agribalyse 4.0`` or ``BAFU``), D target name, E grade, F BAFU location,
  H unit of the target, I conversion factor, J comment.

``Dummy`` as target name means the dataset is replaced by nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import openpyxl

from bafu_background.mapping_line import MappingLine, TargetKind


@dataclass(frozen=True)
class MappingWorkbookReader:
    path: Path

    DUMMY: ClassVar[str] = "dummy"
    NON_AGRI: ClassVar[str] = "non_agri"
    AGRI: ClassVar[str] = "agri"

    def read_non_agri(self) -> tuple[MappingLine, ...]:
        lines = []
        for number, row in self._rows(header_rows=2, width=10):
            target = self._text(row[2])
            dummy = target is None or target.lower() == self.DUMMY
            lines.append(
                MappingLine(
                    source_file=self.NON_AGRI,
                    line=number,
                    replaced_name=self._text(row[0]) or "",
                    replaced_code=None,
                    target_kind=TargetKind.DUMMY if dummy else TargetKind.BAFU,
                    target_name=None if dummy else target,
                    target_location=None if dummy else self._text(row[5]),
                    factor_unit=self._text(row[8]),
                    replaced_per_target=self._number(row[9]),
                    tech_grade=self._text(row[4]),
                    geo_grade=self._text(row[6]),
                    comment=None,
                )
            )
        return tuple(lines)

    def read_agri(self) -> tuple[MappingLine, ...]:
        lines = []
        for number, row in self._rows(header_rows=1, width=10):
            target = self._text(row[3])
            dummy = target is None or target.lower() == self.DUMMY
            database = (self._text(row[2]) or "").lower()
            if dummy:
                kind = TargetKind.DUMMY
            elif database == "bafu":
                kind = TargetKind.BAFU
            else:
                kind = TargetKind.AGRIBALYSE
            code = self._text(row[1])
            lines.append(
                MappingLine(
                    source_file=self.AGRI,
                    line=number,
                    replaced_name=self._text(row[0]) or "",
                    replaced_code=code if code and "::" in code else None,
                    target_kind=kind,
                    target_name=None if dummy else target,
                    target_location=self._text(row[5]) if kind is TargetKind.BAFU else None,
                    factor_unit=self._text(row[7]),
                    replaced_per_target=self._number(row[8]),
                    tech_grade=self._text(row[4]),
                    geo_grade=None,
                    comment=self._text(row[9]),
                )
            )
        return tuple(lines)

    def _rows(self, *, header_rows: int, width: int) -> list[tuple[int, tuple[Any, ...]]]:
        workbook = openpyxl.load_workbook(self.path, read_only=True, data_only=True)
        try:
            sheet = workbook.worksheets[0]
            out = []
            for number, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                if number <= header_rows or not row or self._text(row[0]) is None:
                    continue
                out.append((number, tuple(row) + (None,) * (width - len(row))))
            return out
        finally:
            workbook.close()

    @staticmethod
    def _text(value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        text = " ".join(str(value).split())
        return text or None

    @staticmethod
    def _number(value: Any) -> float | None:
        if value is None or isinstance(value, bool):
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number > 0 else None
