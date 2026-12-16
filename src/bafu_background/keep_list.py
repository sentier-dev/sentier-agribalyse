"""``KeepList``: the Agribalyse datasets a comparison reports on.

ADEME's ``AGB4.0 datasets to keep.xlsx`` has one row per dataset: Brightway
code, process name, reference product, unit, SimaPro category. Identifiers
change between Agribalyse exports, so a row is found by its code first, then by
process name and reference product. Without a workbook every Agribalyse dataset is kept.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd


@dataclass(frozen=True)
class KeepList:
    activities: pd.DataFrame
    foreground_database: str

    def everything(self) -> pd.DataFrame:
        positions = np.flatnonzero(
            (self.activities["database"] == self.foreground_database).to_numpy()
        )
        return pd.DataFrame({"position": positions, "simapro_category": None})

    def read(self, path: Path) -> tuple[pd.DataFrame, list[str]]:
        """``(position, simapro_category)`` rows and the names that were not found."""
        by_code: dict[str, int] = {}
        by_name: dict[str, list[int]] = defaultdict(list)
        by_pair: dict[tuple[str, str], list[int]] = defaultdict(list)
        frame = self.activities
        for i, (database, code, name, product) in enumerate(
            zip(
                frame["database"],
                frame["code"],
                frame["name"],
                frame["reference_product"],
                strict=True,
            )
        ):
            if database == self.foreground_database:
                by_code[f"{database}::{code}"] = i
                by_name[self._key(name)].append(i)
                by_pair[(self._key(name), self._key(product))].append(i)
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            rows = list(workbook.worksheets[0].iter_rows(min_row=2, values_only=True))
        finally:
            workbook.close()
        found: dict[int, str | None] = {}
        missing: list[str] = []
        for row in rows:
            if not row or row[0] is None:
                continue
            cells = tuple(row) + (None,) * (5 - len(row))
            position = by_code.get(str(cells[0]).strip())
            if position is None:
                # Several Agribalyse processes share a name (one per co-product).
                candidates = by_pair.get((self._key(cells[1]), self._key(cells[2])), [])
                if len(candidates) != 1:
                    candidates = by_name.get(self._key(cells[1]), [])
                position = candidates[0] if len(candidates) == 1 else None
            if position is None:
                missing.append(str(cells[1]))
                continue
            found.setdefault(position, None if cells[4] is None else str(cells[4]))
        kept = pd.DataFrame({"position": list(found), "simapro_category": list(found.values())})
        return kept, missing

    @staticmethod
    def _key(name: object) -> str:
        return " ".join(str(name or "").split()).lower()
