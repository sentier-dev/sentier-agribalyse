"""EVEA official AGB 4.0 results reader (licensed-local).

``Impacts AGB40 final.xlsx`` (EVEA share 2026-10-21, export 2026-10-20)
carries ADEME/EVEA's own per-product AGB 4.0 impact results, the true
reference for a same-version backtest (spec O1). The file is pre-publication
and gitignored; the pipeline treats it like every licensed-local artifact:
the vs-EVEA view is emitted only when the file is present.

Layout (sheet ``Compil AGB4.0``): row 0 = impact-category labels, row 1 =
units, then one row per product keyed by the full 4.0 process name, which
carries the ``[Ciqual code: N]`` token (twins ``3000_1`` / ``3000_2``), and
the 25 EF 3.1 columns plus the single score. The 19 pipeline methods are
picked by label (:data:`Evea40ReferenceScores.LABELS`); EVEA's inorganics /
organics sub-indicators and the single score are ignored.

The previous share (``202607_Impacts result Ciqual.xlsx``, 2026-08-12) had a
Code AGB / Code CIQUAL / French-name layout; it is archived under
``source/archive-20260730/`` and no longer read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import ClassVar

import pandas as pd

from utils.ciqual import CIQUAL_CODE_RE


@dataclass(frozen=True)
class Evea40ReferenceScores:
    """Read the EVEA xlsx into the backtest-scores frame shape.

    Output columns match ``dashboard/backtest/scores.parquet``'s vocabulary
    (``Code AGB``, ``Code CIQUAL``, ``Nom du Produit``, ``LCI Name``,
    ``mapped``, ``computed_<method>``) so the score-view emitters can consume
    official results and pipeline results interchangeably. ``Nom du Produit``
    is the process-name stem before the first `` | `` (the sheet has no
    French product name).
    """

    path: Path

    SHEET: ClassVar[str] = "Compil AGB4.0"
    CIQUAL_RE: ClassVar[re.Pattern[str]] = CIQUAL_CODE_RE
    # EVEA column label -> pipeline method long name (BacktestPass1Emitter.LONG_TO_SHORT keys)
    LABELS: ClassVar[MappingProxyType[str, str]] = MappingProxyType(
        {
            "Acidification": "acidification",
            "Climate change": "climate change",
            "Climate change - Biogenic": "climate change: biogenic",
            "Climate change - Fossil": "climate change: fossil",
            "Climate change - Land use and LU change": "climate change: land use and land use change",
            "Ecotoxicity, freshwater": "ecotoxicity: freshwater",
            "Particulate matter": "particulate matter formation",
            "Eutrophication, marine": "eutrophication: marine",
            "Eutrophication, freshwater": "eutrophication: freshwater",
            "Eutrophication, terrestrial": "eutrophication: terrestrial",
            "Human toxicity, cancer": "human toxicity: carcinogenic",
            "Human toxicity, non-cancer": "human toxicity: non-carcinogenic",
            "Ionising radiation": "ionising radiation: human health",
            "Land use": "land use",
            "Ozone depletion": "ozone depletion",
            "Photochemical ozone formation": "photochemical oxidant formation: human health",
            "Resource use, fossils": "energy resources: non-renewable",
            "Resource use, minerals and metals": "material resources: metals/minerals",
            "Water use": "water use",
        }
    )

    def read(self) -> pd.DataFrame:
        raw = pd.read_excel(self.path, sheet_name=self.SHEET, header=None)
        labels = [str(c).strip() for c in raw.iloc[0].tolist()]
        missing = [label for label in self.LABELS if label not in labels]
        if missing:
            raise ValueError(
                f"{self.path.name}: impact-category labels missing from row 0: {missing}"
            )
        body = raw.iloc[2:]
        names = body.iloc[:, 0].astype(str).str.strip()
        codes = names.str.extract(self.CIQUAL_RE, expand=False)
        keep = codes.notna()
        out = pd.DataFrame(
            {
                "Code AGB": codes[keep],
                "Code CIQUAL": codes[keep].str.split("_").str[0],
                "Nom du Produit": names[keep].str.split(" | ", regex=False).str[0],
                "LCI Name": names[keep],
                "mapped": True,
            }
        )
        value_cols = []
        for label, long in self.LABELS.items():
            col = f"computed_{long}"
            out[col] = pd.to_numeric(body.loc[keep].iloc[:, labels.index(label)], errors="coerce")
            value_cols.append(col)
        # A name can carry the token without being a scored product (note or
        # subtotal rows, ``n/a`` cells): keep only rows with at least one value.
        out = out[out[value_cols].notna().any(axis=1)]
        # Twin products share a CIQUAL code but carry distinct Code AGB
        # (``1029_1`` / ``1029_2``): keep both, dedup on Code AGB only.
        return out.drop_duplicates(subset="Code AGB", keep="first").reset_index(drop=True)
