"""``ComparisonReport``: the comparison as one workbook plus parquet tables.

Sheets: ``README``, ``products`` (the comparison table: each kept Agribalyse
dataset on both backgrounds), ``product_summary``, ``climate_drivers`` (what moves the largest movers),
``pairs`` (one row per
mapping line; ratios and replacement scores, never the score of a single
ecoinvent dataset), ``pair_summary``, ``lines_not_applied``,
``unmapped_ecoinvent_inputs`` (names and usage only).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from bafu_background.bafu_source import EfCategory
from bafu_background.comparison import ComparisonResult
from bafu_background.mapping_line import ResolvedLine


@dataclass(frozen=True)
class ComparisonReport:
    result: ComparisonResult
    categories: tuple[EfCategory, ...]
    context: Mapping[str, Any]
    """Free-form provenance for the README sheet and ``run_report.json``."""

    def product_summary(self) -> pd.DataFrame:
        rows = []
        for category in self.categories:
            pct = self.result.products[f"{category.short}_pct"].dropna()
            rows.append(
                {
                    "category": category.label,
                    "short": category.short,
                    "n": len(pct),
                    "median_pct": pct.median(),
                    "q1_pct": pct.quantile(0.25),
                    "q3_pct": pct.quantile(0.75),
                    "within_10pct": float((pct.abs() <= 10).mean()) if len(pct) else np.nan,
                    "within_25pct": float((pct.abs() <= 25).mean()) if len(pct) else np.nan,
                    "beyond_100pct": float((pct.abs() > 100).mean()) if len(pct) else np.nan,
                }
            )
        return pd.DataFrame(rows)

    def pair_summary(self) -> pd.DataFrame:
        pairs = self.result.pairs
        rows = []
        for category in self.categories:
            rows.append(self._ratio_row(pairs, category, "all lines"))
        climate = next((c for c in self.categories if c.short == "climate"), self.categories[0])
        for grade, group in pairs.groupby(pairs["tech_grade"].fillna("none")):
            rows.append(self._ratio_row(group, climate, f"technology grade {grade}"))
        for kind, group in pairs.groupby("target_kind"):
            rows.append(self._ratio_row(group, climate, f"target: {kind}"))
        return pd.DataFrame(rows)

    @staticmethod
    def _ratio_row(pairs: pd.DataFrame, category: EfCategory, scope: str) -> dict[str, Any]:
        ratio = pairs[f"{category.short}_ratio"].dropna()
        ratio = ratio[pairs.loc[ratio.index, "target_kind"] != "dummy"]
        positive = ratio[ratio > 0]
        log = np.abs(np.log10(positive)) if len(positive) else pd.Series(dtype=float)
        n = len(ratio)
        return {
            "scope": scope,
            "category": category.label,
            "n": n,
            "median_ratio": ratio.median() if n else np.nan,
            "within_10pct": float(((ratio > 0.9) & (ratio < 1.1)).mean()) if n else np.nan,
            "within_factor_2": float((log <= np.log10(2)).sum() / n) if n else np.nan,
            "beyond_factor_10": float(((log > 1).sum() + (ratio <= 0).sum()) / n) if n else np.nan,
        }

    def readme(self) -> pd.DataFrame:
        lines = [
            (
                "What",
                "Agribalyse datasets scored on the ecoinvent background and on the BAFU "
                "background, with ADEME's AGB x BAFU mappings applied.",
            ),
            (
                "Method",
                "EF 3.1 factors of sentier-methods on both backgrounds. ecoinvent and "
                "Agribalyse flows reach EF 3.1 through sentier-mappings. These are not "
                "ADEME's SimaPro EF factors, so the ecoinvent-background scores differ "
                "from the published Agribalyse results.",
            ),
            (
                "products",
                "<category>_ecoinvent and <category>_bafu are scores per unit of the "
                "dataset; <category>_pct = 100 x (bafu - ecoinvent) / |ecoinvent|.",
            ),
            (
                "pairs",
                "<category>_ratio = impact of the replacement / impact of the replaced "
                "dataset, for the quantity that replaces one unit. 1 = same impact.",
            ),
            (
                "pairs: usage",
                "Output of the replaced dataset needed to supply one unit of every "
                "kept dataset; usage_climate multiplies it by its climate score. "
                "Chains are counted at every level: a ranking, not a share.",
            ),
            (
                "target_per_replaced",
                "Units of the replacement that stand for one unit of the "
                "replaced dataset: 1 / ADEME's conversion factor, or the "
                "unit conversion when the line has no factor.",
            ),
            (
                "unmapped_ecoinvent_inputs",
                "ecoinvent datasets the kept datasets still call after the swap, because no mapping "
                "line covers. They keep their ecoinvent score.",
            ),
        ]
        lines += [
            (str(key), json.dumps(value, default=str) if not isinstance(value, str) else value)
            for key, value in self.context.items()
        ]
        lines += [(f"check: {key}", str(value)) for key, value in self.result.checks.items()]
        return pd.DataFrame(lines, columns=["item", "value"])

    def write(self, out_dir: Path, lines: Sequence[ResolvedLine]) -> Path:
        out_dir.mkdir(parents=True, exist_ok=True)
        result = self.result
        not_applied = result.lines[result.lines["status"] != ResolvedLine.OK]
        result.products.to_parquet(out_dir / "products.parquet", index=False)
        result.pairs.to_parquet(out_dir / "pairs.parquet", index=False)
        result.lines.to_parquet(out_dir / "lines.parquet", index=False)
        result.drivers.to_parquet(out_dir / "climate_drivers.parquet", index=False)
        report = {
            "context": dict(self.context),
            "checks": result.checks,
            "line_status": result.lines["status"].value_counts().to_dict(),
        }
        (out_dir / "run_report.json").write_text(json.dumps(report, indent=2, default=str))
        ratio_columns = [c for c in result.pairs.columns if c.endswith("_ratio")]
        target_columns = [c for c in result.pairs.columns if c.endswith("_target")]
        lead = [c for c in result.pairs.columns if c not in ratio_columns + target_columns]
        pairs = result.pairs[lead + ratio_columns + target_columns].sort_values(
            "usage_climate", ascending=False, key=np.abs
        )
        path = out_dir / "agribalyse_ecoinvent_vs_bafu.xlsx"
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            self.readme().to_excel(writer, sheet_name="README", index=False)
            result.products.to_excel(writer, sheet_name="products", index=False)
            self.product_summary().to_excel(writer, sheet_name="product_summary", index=False)
            result.drivers.to_excel(writer, sheet_name="climate_drivers", index=False)
            pairs.to_excel(writer, sheet_name="pairs", index=False)
            self.pair_summary().to_excel(writer, sheet_name="pair_summary", index=False)
            not_applied.to_excel(writer, sheet_name="lines_not_applied", index=False)
            result.unmapped_inputs.drop(columns=["usage_climate"]).to_excel(
                writer, sheet_name="unmapped_ecoinvent_inputs", index=False
            )
        return path
