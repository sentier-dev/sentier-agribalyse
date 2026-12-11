"""``DashboardData``: the comparison as one JSON file for the dashboard page.

``dashboard/<version>/bafu_background_dashboard.html`` reads
``bafu_background/dashboard.json``: the product x category table (both
backgrounds and the shift), box statistics per product group, and the
mapping lines that were not applied as written.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
import pandas as pd

from bafu_background.mapping_line import ResolvedLine
from bafu_background.report import ComparisonReport


@dataclass(frozen=True)
class DashboardData:
    report: ComparisonReport

    FILE_NAME: ClassVar[str] = "dashboard.json"
    SIGNIFICANT: ClassVar[int] = 4
    GROUP_LEVELS: ClassVar[int] = 2
    GROUP_PREFIX: ClassVar[str] = "Agricultural"
    """Leading SimaPro category shared by most datasets, dropped from group names."""
    QUANTILES: ClassVar[tuple[float, ...]] = (0.05, 0.25, 0.5, 0.75, 0.95)

    def write(self, out_dir: Path) -> Path:
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / self.FILE_NAME
        path.write_text(json.dumps(self.payload(), separators=(",", ":"), allow_nan=False))
        return path

    def payload(self) -> dict[str, Any]:
        result = self.report.result
        shorts = [c.short for c in self.report.categories]
        groups = self._groups(result.products)
        names = sorted(set(groups))
        return {
            "meta": {
                "context": json.loads(json.dumps(dict(self.report.context), default=str)),
                "checks": {k: self._number(v) for k, v in result.checks.items()},
                "line_status": {
                    str(k): int(v) for k, v in result.lines["status"].value_counts().items()
                },
            },
            "categories": [{"short": c.short, "label": c.label} for c in self.report.categories],
            "groups": names,
            "products": self._products(result.products, shorts, groups, names),
            "boxes": self._boxes(result.products, shorts, groups, names),
            "lines_not_applied": self._records(
                result.lines[result.lines["status"] != ResolvedLine.OK]
            ),
        }

    def _groups(self, products: pd.DataFrame) -> list[str]:
        if "simapro_category" not in products.columns:
            return [""] * len(products)
        out = []
        for value in products["simapro_category"].fillna(""):
            parts = [p.strip() for p in str(value).split("\\") if p.strip()]
            if len(parts) > 1 and parts[0] == self.GROUP_PREFIX:
                parts = parts[1:]
            out.append(" / ".join(parts[: self.GROUP_LEVELS]))
        return out

    def _products(
        self, products: pd.DataFrame, shorts: list[str], groups: list[str], names: list[str]
    ) -> list[list[Any]]:
        index = {name: i for i, name in enumerate(names)}
        blocks = {
            side: products[[f"{s}_{side}" for s in shorts]].to_numpy(dtype=float)
            for side in ("ecoinvent", "bafu", "pct")
        }
        still = products.get("climate_bafu_still_from_ecoinvent_pct")
        rows = []
        for i, row in enumerate(products.itertuples(index=False)):
            rows.append(
                [
                    row.code,
                    row.name,
                    row.reference_product,
                    row.unit,
                    index[groups[i]],
                    self._number(still.iloc[i]) if still is not None else None,
                    [self._number(v) for v in blocks["ecoinvent"][i]],
                    [self._number(v) for v in blocks["bafu"][i]],
                    [self._number(v) for v in blocks["pct"][i]],
                ]
            )
        return rows

    def _boxes(
        self, products: pd.DataFrame, shorts: list[str], groups: list[str], names: list[str]
    ) -> dict[str, Any]:
        pct = products[[f"{s}_pct" for s in shorts]].to_numpy(dtype=float)
        labels = np.array(groups, dtype=object)
        return {
            "all": self._box_rows(pct),
            "by_group": {name: self._box_rows(pct[labels == name]) for name in names},
        }

    def _box_rows(self, pct: np.ndarray) -> list[dict[str, Any]]:
        rows = []
        for column in pct.T:
            values = column[np.isfinite(column)]
            if not len(values):
                rows.append({"n": 0})
                continue
            p5, q1, median, q3, p95 = np.quantile(values, self.QUANTILES)
            rows.append(
                {
                    "n": len(values),
                    "p5": self._number(p5),
                    "q1": self._number(q1),
                    "median": self._number(median),
                    "q3": self._number(q3),
                    "p95": self._number(p95),
                    "within_10": self._number(float((np.abs(values) <= 10).mean())),
                    "within_25": self._number(float((np.abs(values) <= 25).mean())),
                    "beyond_100": self._number(float((np.abs(values) > 100).mean())),
                }
            )
        return rows

    def _records(self, frame: pd.DataFrame) -> list[dict[str, Any]]:
        return [
            {str(k): self._number(v) for k, v in record.items()}
            for record in frame.to_dict(orient="records")
        ]

    @classmethod
    def _number(cls, value: Any) -> Any:
        """JSON-safe value: numbers to ``SIGNIFICANT`` digits, missing to ``None``."""
        if value is None or isinstance(value, str | bool):
            return value
        if isinstance(value, int | np.integer):
            return int(value)
        if isinstance(value, float | np.floating):
            number = float(value)
            if not math.isfinite(number):
                return None
            return float(f"{number:.{cls.SIGNIFICANT}g}")
        return None if pd.isna(value) else str(value)
