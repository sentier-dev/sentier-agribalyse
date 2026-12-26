"""M4 dashboard score views (spec §5) — the two emitters.

* :class:`EmissionViewCsvEmitter` — **View 1 (primary)**: absolute
  per-product × per-method scores. Needs no reference data; the
  dashboard renders magnitudes instead of %diffs.
* :class:`CrossVersionCsvEmitter` — **View 2**: AGB 4.0 vs AGB 3.2 %Δ,
  joined on CIQUAL code, with an added/dropped product manifest.
  Deltas are *cross-version change*, not error — the dashboard labels
  them "Δ vs AGB 3.2" with magnitude bands, never pass/fail.

Both reuse :class:`BacktestPass1Emitter`'s short-column vocabulary so
the dashboard HTML consumes all three CSVs with one parser.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import pandas as pd

from reporting.backtest_dashboard_csv import BacktestPass1Emitter

_HEADER: tuple[str, ...] = ("code", "name", "mapped_to", "type", "resolution")


def norm_code(code: object) -> str:
    """Canonical product-code key: leading zeros stripped from the numeric
    part, twin suffix kept (``0001`` → ``1``, ``0013_2`` → ``13_2``).

    ADEME's 4.0 results sheet, which the backtest reads, writes the CIQUAL
    code ``1`` and the AGB code ``0001`` of the same new product; the 4.0
    catalog and EVEA's sheet write ``0001``.
    """
    text = str(code).strip()
    head, sep, tail = text.partition("_")
    head = head.lstrip("0") or "0" if head.isdigit() else head
    return f"{head}{sep}{tail}"


def _base_record(row: pd.Series) -> dict:
    return {
        "code": row.get("Code CIQUAL", ""),
        "name": row.get("Nom du Produit", ""),
        "mapped_to": row.get("LCI Name", ""),
        "type": "",
        "resolution": "mapped",
    }


@dataclass(frozen=True)
class EmissionViewCsvEmitter:
    """Write ``dashboard/emissions.csv`` — absolute computed scores."""

    out_path: Path

    LONG_TO_SHORT: ClassVar = BacktestPass1Emitter.LONG_TO_SHORT
    SHORT_ORDER: ClassVar = BacktestPass1Emitter.SHORT_ORDER

    def emit(self, scores_df: pd.DataFrame) -> int:
        rows = []
        mapped = scores_df[scores_df.get("mapped", True) == True]  # noqa: E712
        for _, row in mapped.iterrows():
            record = _base_record(row)
            for long, short in self.LONG_TO_SHORT.items():
                val = row.get(f"computed_{long}")
                record[short] = "" if val is None or pd.isna(val) else float(val)
            rows.append(record)
        out = pd.DataFrame(rows, columns=list(_HEADER) + list(self.SHORT_ORDER))
        self.out_path.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(self.out_path, index=False)
        return len(out)


@dataclass(frozen=True)
class CrossVersionCsvEmitter:
    """Write ``dashboard/cross_version.csv`` + the added/dropped manifest.

    ``%Δ = (v4.0 − v3.2) / |v3.2| × 100`` per method, guarded:

    * zero 3.2 baseline → blank cell (not inf);
    * both versions below 1% of the method's median |3.2 baseline| →
      ``0.0`` (numerical noise at method scale, ``NearZeroFloor``
      semantics);
    * ``|%Δ| > FOLD_CAP_PCT`` → blank — past a 10× fold change the
      percentage lens reads as an error instead of a change (Pastis
      cc_luc was +23,000% off a 0.002 baseline, 1.5% of the method
      median, so no median-fraction floor can catch it without blanking
      the method's whole low tail). The absolute-emissions view carries
      the real signal; the manifest counts every suppressed cell per
      method under ``suppressed``.

    The manifest also records CIQUAL codes present in only one version
    so the dashboard can list them.

    Rows carry both sides of the join by name: ``name``/``mapped_to``
    stay the 4.0 product/LCI names (shared parser vocabulary) and
    ``name_32``/``mapped_to_32`` hold the 3.2 counterparts.
    """

    out_path: Path
    meta_path: Path

    HEADER_32: ClassVar[tuple[str, ...]] = ("name_32", "mapped_to_32")

    LONG_TO_SHORT: ClassVar = BacktestPass1Emitter.LONG_TO_SHORT
    SHORT_ORDER: ClassVar = BacktestPass1Emitter.SHORT_ORDER
    NEAR_ZERO_FACTOR: ClassVar[float] = 0.01
    FOLD_CAP_PCT: ClassVar[float] = 1000.0

    def emit(self, scores_40: pd.DataFrame, scores_32: pd.DataFrame) -> int:
        v40, v32, notes = self._align(scores_40, scores_32)
        common = sorted(set(v40.index) & set(v32.index))
        thresholds = self._near_zero_thresholds(v32)
        suppressed = {
            short: {"near_zero": 0, "fold_capped": 0} for short in self.LONG_TO_SHORT.values()
        }

        rows = []
        for ciqual in common:
            r40, r32 = v40.loc[ciqual], v32.loc[ciqual]
            record = _base_record(r40)
            record["code"] = self._code_of(r40)
            record["name_32"] = r32.get("Nom du Produit", "")
            record["mapped_to_32"] = r32.get("LCI Name", "")
            for long, short in self.LONG_TO_SHORT.items():
                a = r40.get(f"computed_{long}")
                b = r32.get(f"computed_{long}")
                if a is None or b is None or pd.isna(a) or pd.isna(b) or float(b) == 0.0:
                    record[short] = ""
                    continue
                a, b = float(a), float(b)
                thr = thresholds.get(short, 0.0)
                if thr > 0.0 and abs(a) < thr and abs(b) < thr:
                    record[short] = 0.0
                    suppressed[short]["near_zero"] += 1
                    continue
                pct = (a - b) / abs(b) * 100.0
                if abs(pct) > self.FOLD_CAP_PCT:
                    record[short] = ""
                    suppressed[short]["fold_capped"] += 1
                    continue
                record[short] = round(pct, 4)
            rows.append(record)
        columns = list(_HEADER) + list(self.HEADER_32) + list(self.SHORT_ORDER)
        out = pd.DataFrame(rows, columns=columns)
        self.out_path.parent.mkdir(parents=True, exist_ok=True)
        out.to_csv(self.out_path, index=False)

        manifest = {
            "baseline": "agribalyse-3.2 (pipeline-consistent scores)",
            "n_common": len(common),
            "near_zero_factor": self.NEAR_ZERO_FACTOR,
            "fold_cap_pct": self.FOLD_CAP_PCT,
            "suppressed": suppressed,
            "only_in_40": self._manifest_entries(v40, set(v40.index) - set(v32.index)),
            "only_in_32": self._manifest_entries(v32, set(v32.index) - set(v40.index)),
        }
        if notes is not None:
            manifest["twins"] = notes
        self.meta_path.parent.mkdir(parents=True, exist_ok=True)
        self.meta_path.write_text(json.dumps(manifest, indent=1, sort_keys=True))
        return len(out)

    def _near_zero_thresholds(self, v32: pd.DataFrame) -> dict[str, float]:
        """Per-method ``NEAR_ZERO_FACTOR × median(|3.2 baseline|)``."""
        out: dict[str, float] = {}
        for long, short in self.LONG_TO_SHORT.items():
            col = f"computed_{long}"
            if col not in v32.columns:
                out[short] = 0.0
                continue
            baseline = pd.to_numeric(v32[col], errors="coerce").abs().dropna()
            baseline = baseline[baseline > 0.0]
            out[short] = self.NEAR_ZERO_FACTOR * float(baseline.median()) if len(baseline) else 0.0
        return out

    def _align(
        self, scores_a: pd.DataFrame, scores_b: pd.DataFrame
    ) -> tuple[pd.DataFrame, pd.DataFrame, dict | None]:
        """Index both mapped frames by the join key (CIQUAL code here).

        Returns the two frames plus optional join notes for the manifest.
        Subclasses override to join on a different key."""
        return self._mapped_by_ciqual(scores_a), self._mapped_by_ciqual(scores_b), None

    @staticmethod
    def _code_of(row: pd.Series) -> str:
        """Value of the CSV ``code`` column (the dashboard's row key)."""
        return str(row.get("Code CIQUAL", ""))

    @staticmethod
    def _mapped_by_ciqual(df: pd.DataFrame) -> pd.DataFrame:
        mapped = df[df.get("mapped", True) == True]  # noqa: E712
        mapped = mapped.assign(_ciqual=mapped["Code CIQUAL"].astype(str))
        return mapped.drop_duplicates(subset="_ciqual", keep="first").set_index("_ciqual")

    @staticmethod
    def _manifest_entries(df: pd.DataFrame, ciquals: set) -> list[dict]:
        return [
            {"ciqual": c, "name": str(df.loc[c].get("Nom du Produit", ""))} for c in sorted(ciquals)
        ]


@dataclass(frozen=True)
class VsEveaCsvEmitter(CrossVersionCsvEmitter):
    """Write ``dashboard/vs_evea.csv`` — our 4.0 scores vs EVEA's official
    AGB 4.0 results (same-version model error, spec O1).

    Reuses the cross-version %Δ mechanics and guards verbatim; only the
    baseline label differs. In the emitted CSV the ``name_32``/
    ``mapped_to_32`` columns carry EVEA's product/LCI names (the
    dashboard labels them per view)."""

    BASELINE_LABEL: ClassVar[str] = (
        "EVEA official AGB 4.0 results (Impacts AGB40 final.xlsx, export 2026-10-20)"
    )

    def emit(self, scores_40: pd.DataFrame, scores_ref: pd.DataFrame) -> int:
        n = super().emit(scores_40, scores_ref)
        manifest = json.loads(self.meta_path.read_text())
        manifest["baseline"] = self.BASELINE_LABEL
        self.meta_path.write_text(json.dumps(manifest, indent=1, sort_keys=True))
        return n

    @staticmethod
    def _code_of(row: pd.Series) -> str:
        # Twins (``1029_1`` / ``1029_2``) need distinct row keys; Code AGB
        # is also the decomp filename stem the dashboard fetches.
        return str(row.get("Code AGB", row.get("Code CIQUAL", "")))

    def _align(
        self, scores_a: pd.DataFrame, scores_b: pd.DataFrame
    ) -> tuple[pd.DataFrame, pd.DataFrame, dict | None]:
        """Join OUR products to EVEA's rows on ``Code AGB``.

        EVEA's sheet lists twin products under one CIQUAL code with
        suffixed Code AGB (``1029_1``/``1029_2``); a CIQUAL keep-first join
        pairs arbitrary twins (mango −95 %, chicory +1924 % were such
        artefacts). Rules, per product of ours:

        1. exact Code AGB match;
        2. else, among EVEA rows with the same CIQUAL, the one whose
           ``LCI Name`` equals ours (noted under ``lci_matched``); with no
           such row the product is left unmatched (noted under
           ``unmatched`` with the candidate codes, and listed in
           ``only_in_40``).

        Both frames come back indexed by OUR Code AGB."""
        if "Code AGB" not in scores_a.columns or "Code AGB" not in scores_b.columns:
            return super()._align(scores_a, scores_b)
        ours = scores_a[scores_a.get("mapped", True) == True].copy()  # noqa: E712
        ref = scores_b[scores_b.get("mapped", True) == True].copy()  # noqa: E712
        # Keys are normalised (``norm_code``) on both sides; the CSV ``code``
        # column keeps OUR Code AGB verbatim (it is the decomp filename stem).
        ours["_key"] = ours["Code AGB"].map(norm_code)
        ours = ours.drop_duplicates(subset="_key", keep="first").set_index("_key")
        ref["_agb"] = ref["Code AGB"].map(norm_code)
        ref["_ciq"] = ref["Code CIQUAL"].map(norm_code)
        ref = ref.drop_duplicates(subset="_agb", keep="first")
        by_agb = ref.set_index("_agb", drop=False)
        by_ciq = {c: g for c, g in ref.groupby("_ciq")}
        notes: dict[str, list] = {"lci_matched": [], "unmatched": []}
        matched: dict[str, pd.Series] = {}
        for key, row in ours.iterrows():
            if key in by_agb.index:
                matched[key] = by_agb.loc[key]
                continue
            cands = by_ciq.get(norm_code(row.get("Code CIQUAL", "")))
            if cands is None or cands.empty:
                continue
            # CIQUAL fallback: only a row with the SAME LCI name is the same
            # product (seasonal variants 20047_2/_3 vs EVEA's single
            # 20047_1; shrimp 'cooked' vs 'cooked at plant' / 'pan fried').
            same_lci = cands[cands["LCI Name"].astype(str) == str(row.get("LCI Name", ""))]
            if len(same_lci) >= 1:
                matched[key] = same_lci.iloc[0]
                notes["lci_matched"].append(key)
            else:
                notes["unmatched"].append({"code": key, "evea_codes": list(cands["_agb"])})
        # Reference frame re-indexed by OUR key; unmatched EVEA rows keep
        # their own Code AGB as index so the manifest lists them as only_in_ref.
        used = {str(r["_agb"]) for r in matched.values()}
        rest = by_agb[~by_agb.index.isin(used)]
        v_ref = pd.concat([pd.DataFrame(matched).T, rest]) if matched else rest
        v_ref = v_ref.drop(columns=[c for c in ("_agb", "_ciq") if c in v_ref.columns])
        v_ref.index.name = None
        return ours, v_ref, notes


@dataclass(frozen=True)
class Catalog40NameResolver:
    """Rewrite ``LCI Name`` to the actual AGB 4.0 catalog name.

    The backtest iterates ADEME's results sheet of the release, so every
    scores row keeps the sheet's ``LCI Name``; the 4.0 process really scored
    is only identified by ``product_db``/``product_code``, and its catalog
    name (``… | at consumer {FR} [Ciqual code: …] U``) is not the sheet's.
    The dashboard's "mapped to" column must name the 4.0 process, so resolve
    the key against the registry product catalog. Rows without a key or
    without a catalog entry keep their original name.
    """

    catalog: pd.DataFrame

    def apply(self, scores: pd.DataFrame) -> pd.DataFrame:
        if "product_db" not in scores.columns or "product_code" not in scores.columns:
            return scores.copy()
        names = {(str(r.database), str(r.code)): str(r.name) for r in self.catalog.itertuples()}

        def resolve(row: pd.Series) -> str:
            found = names.get((str(row["product_db"]), str(row["product_code"])))
            return found if found is not None else row["LCI Name"]

        return scores.assign(**{"LCI Name": scores.apply(resolve, axis=1)})


@dataclass(frozen=True)
class UnreferencedCiqualFinder:
    """Find catalog products whose CIQUAL code is missing from a score set.

    The 4.0 catalog names CIQUAL products that ADEME's 4.0 results sheet,
    the list the backtest iterates, does not hold; the emission view must
    still cover them (spec §5 View 1: every product). Measured on the
    11 Dec 2026 build: the catalog names 2,497 CIQUAL codes, the sheet
    2,425 (in 2,452 rows), and this finds 99 products. Reading the 4.0 sheet
    instead of the 3.2 one did not make that fewer: the two sheets differ by
    one code each way (20079 only in 4.0, 20068 only in 3.2), so one product
    swapped and the count stayed at 99.
    """

    CIQUAL_RE: ClassVar[re.Pattern[str]] = re.compile(r"\[Ciqual code:\s*(\d+)\]")

    def find(self, product_catalog: pd.DataFrame, scored_ciquals: set[str]) -> pd.DataFrame:
        products = product_catalog[product_catalog["type"] == "product"]
        scored_norm = {norm_code(c) for c in scored_ciquals}
        rows = []
        for r in products.itertuples():
            m = self.CIQUAL_RE.search(str(r.name))
            if m is None or norm_code(m.group(1)) in scored_norm:
                continue
            rows.append(
                {
                    "ciqual": m.group(1),
                    "database": str(r.database),
                    "code": str(r.code),
                    "name": str(r.name),
                }
            )
        out = pd.DataFrame(rows, columns=["ciqual", "database", "code", "name"])
        return out.drop_duplicates(subset="ciqual", keep="first").reset_index(drop=True)


@dataclass(frozen=True)
class ScoreViewsReport:
    """Tiny value object the CLI prints as JSON."""

    n_emission_rows: int
    n_cross_version_rows: int
    n_vs_evea_rows: int = 0

    def as_dict(self) -> dict:
        return {
            "emissions_rows": self.n_emission_rows,
            "cross_version_rows": self.n_cross_version_rows,
            "vs_evea_rows": self.n_vs_evea_rows,
        }
