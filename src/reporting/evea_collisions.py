"""``evea_collisions.py`` — find name/identity collisions in EVEA's SimaPro library.

The licensed AGB 4.0 W/EI export (``source/AGB40_W_EI.CSV``) ships every
ecoinvent dataset EVEA used as a ``Copied from Ecoinvent`` block. Each block
carries a SimaPro name (``Biowaste {RoW}| market for | Cut-off, S ...``) and,
in its comment, the ecoinvent identity it was copied from
(``Source: <activity uuid>_<product uuid>``; bw2io's code is
``md5(activity + product)``).

For some blocks the two disagree: the name says ``market for biowaste {RoW}``
while the content is ``market for biowaste {IN}``, or the name says
``market for electricity, medium voltage {GR}`` while the content is the
near-zero ``electricity, from municipal waste incineration to generic market``
dataset. AGB recipes reference the NAME, so EVEA's official results use the
wrong dataset while this pipeline (which links by name) uses the intended one.

The audit:

* :class:`CopiedBlockScanner` streams the W/EI CSV into :class:`CopiedBlock`.
* :class:`CollisionDetector` compares each block's name-implied dataset
  (product, location, activity kind) with its UUID identity.
* :class:`ForegroundRerouter` + :class:`AdjointScorer` measure what each
  collision does to every product: re-point the AGB foreground's inputs from
  the intended dataset to the one EVEA actually used, and rescore all products
  with one transposed solve per method.
* :class:`ProductNoteWriter` turns closed gaps into per-product dashboard
  notes (``product_reasons.json``).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import numpy as np
import pandas as pd
from scipy import sparse as sp


@dataclass(frozen=True)
class CopiedBlock:
    """One ``Copied from Ecoinvent`` process block of the W/EI export."""

    identifier: str
    sp_name: str
    activity_uuid: str
    product_uuid: str

    @property
    def ei_code(self) -> str | None:
        """bw2io code of the ecoinvent dataset the block was copied from."""
        if not self.activity_uuid or not self.product_uuid:
            return None
        return hashlib.md5((self.activity_uuid + self.product_uuid).encode()).hexdigest()


@dataclass(frozen=True)
class CopiedBlockScanner:
    """Stream the W/EI SimaPro CSV and return its copied ecoinvent blocks."""

    path: Path

    SOURCE_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"Source: ([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})_"
        r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
    )
    MARKER: ClassVar[str] = "Copied from Ecoinvent"

    def scan(self) -> list[CopiedBlock]:
        out: list[CopiedBlock] = []
        block: dict[str, str] = {}
        section: str | None = None
        in_process = False
        with open(self.path, encoding="latin-1") as fh:
            for raw in fh:
                line = raw.rstrip("\r\n")
                if line == "Process" and not in_process:
                    in_process, section, block = True, None, {}
                    continue
                if not in_process:
                    continue
                if line == "End":
                    copied = self._finish(block)
                    if copied is not None:
                        out.append(copied)
                    in_process = False
                    continue
                if not line:
                    section = None
                    continue
                if section is None:
                    section = line
                    continue
                self._absorb(block, section, line)
        return out

    @staticmethod
    def _absorb(block: dict[str, str], section: str, line: str) -> None:
        if section == "Process identifier" and "identifier" not in block:
            block["identifier"] = line.strip()
        elif section == "Comment":
            block["comment"] = block.get("comment", "") + line
        elif section in ("Products", "Waste treatment") and "name" not in block:
            block["name"] = line.split(";")[0].strip()

    def _finish(self, block: Mapping[str, str]) -> CopiedBlock | None:
        name = block.get("name", "")
        if self.MARKER not in name:
            return None
        m = self.SOURCE_RE.search(block.get("comment", ""))
        return CopiedBlock(
            identifier=block.get("identifier", ""),
            sp_name=name,
            activity_uuid=m.group(1) if m else "",
            product_uuid=m.group(2) if m else "",
        )


class CopyName:
    """Parse ``Product {LOC}| activity | Cut-off, S ...`` SimaPro names."""

    PATTERN: ClassVar[re.Pattern[str]] = re.compile(r"^(.*?) \{(.+?)\}\| ?(.*?) \| Cut-off")

    @classmethod
    def parse(cls, name: str) -> tuple[str, str, str] | None:
        m = cls.PATTERN.match(name)
        if m is None:
            return None
        return m.group(1), m.group(2), m.group(3)


class ActivityKind:
    """Coarse activity class: ``market``, ``group`` (market group) or ``other``."""

    @staticmethod
    def of(name: str) -> str:
        if name.startswith("market group"):
            return "group"
        if name.startswith("market for"):
            return "market"
        return "other"


@dataclass(frozen=True)
class Collision:
    """A copied block whose name and ecoinvent identity disagree."""

    sp_name: str
    intended_code: str
    actual_code: str
    intended_label: str
    actual_label: str


@dataclass(frozen=True)
class CollisionDetector:
    """Compare each block's name-implied dataset with its UUID identity.

    ``catalog`` is the ecoinvent activity catalog (``code``, ``name``,
    ``reference_product``, ``location``). A block collides when its identity's
    location differs from the name's ``{LOC}`` or the activity kind differs
    (``market for`` name holding a producer dataset, etc.). The intended
    dataset is the unique catalog entry with the identity's reference product,
    the name's location and the name's activity kind; ambiguous or missing
    candidates are skipped (nothing to compare against).
    """

    catalog: pd.DataFrame

    def detect(
        self,
        blocks: Iterable[CopiedBlock],
        code_of: Callable[[str], str | None] | None = None,
    ) -> list[Collision]:
        by_code = self.catalog.set_index("code")
        by_key: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for code, name, rp, loc in self.catalog[
            ["code", "name", "reference_product", "location"]
        ].itertuples(index=False):
            by_key.setdefault((str(rp).lower(), str(loc)), []).append((str(name), str(code)))
        out: list[Collision] = []
        for block in blocks:
            actual = code_of(block.identifier) if code_of else block.ei_code
            parsed = CopyName.parse(block.sp_name)
            if actual is None or parsed is None or actual not in by_code.index:
                continue
            _, loc, act = parsed
            row = by_code.loc[actual]
            if row["location"] == loc and ActivityKind.of(row["name"]) == ActivityKind.of(act):
                continue
            intended = self._intended(by_key, row, loc, act)
            if intended is None:
                continue
            irow = by_code.loc[intended]
            out.append(
                Collision(
                    sp_name=block.sp_name,
                    intended_code=intended,
                    actual_code=actual,
                    intended_label=f"{irow['name']} {{{irow['location']}}}",
                    actual_label=f"{row['name']} {{{row['location']}}}",
                )
            )
        return out

    @staticmethod
    def _intended(
        by_key: Mapping[tuple[str, str], list[tuple[str, str]]],
        actual_row: pd.Series,
        loc: str,
        act: str,
    ) -> str | None:
        kind = ActivityKind.of(act)
        cands = by_key.get((str(actual_row["reference_product"]).lower(), loc), [])
        same_kind = [code for name, code in cands if ActivityKind.of(name) == kind]
        if kind == "other":
            named = [code for name, code in cands if act and act in name]
            same_kind = named or same_kind
        return same_kind[0] if len(same_kind) == 1 else None


@dataclass(frozen=True)
class ForegroundRerouter:
    """Move foreground inputs from one technosphere row to another.

    Only columns flagged in ``foreground_cols`` (AGB activities) are touched;
    ecoinvent consumers and diagonals keep their entries. Returns a new
    matrix; the input is not mutated.
    """

    foreground_cols: np.ndarray

    def reroute(self, a: sp.csr_matrix, from_row: int, to_row: int) -> sp.csr_matrix:
        coo = a.tocoo()
        rows = coo.row.copy()
        move = (rows == from_row) & (coo.col != from_row) & self.foreground_cols[coo.col]
        rows[move] = to_row
        return sp.csr_matrix((coo.data, (rows, coo.col)), shape=a.shape)


@dataclass(frozen=True)
class AdjointScorer:
    """Unit scores of every activity: ``y = A^-T (B^T q^T + c^T)`` per method."""

    use_pardiso: bool = True

    def unit_scores(
        self,
        a: sp.spmatrix,
        b: sp.spmatrix,
        methods: Mapping[str, sp.spmatrix],
        corrections: Mapping[str, sp.spmatrix] | None = None,
    ) -> dict[str, np.ndarray]:
        at = sp.csc_matrix(a.T)
        solve = self._solver(at)
        out: dict[str, np.ndarray] = {}
        for key, q in methods.items():
            rhs = np.asarray((b.T @ q.T).todense()).ravel()
            corr = (corrections or {}).get(key)
            if corr is not None:
                rhs = rhs + np.asarray(corr.todense()).ravel()
            out[key] = solve(rhs)
        return out

    def _solver(self, at: sp.csc_matrix) -> Callable[[np.ndarray], np.ndarray]:
        if self.use_pardiso:
            try:
                import pypardiso

                solver = pypardiso.PyPardisoSolver()
                solver.factorize(at)
                return lambda rhs: solver.solve(at, rhs)
            except ImportError:
                pass
        from scipy.sparse.linalg import splu

        lu = splu(at)
        return lu.solve


@dataclass(frozen=True)
class EveaDelta:
    """Signed %Δ of our scores vs EVEA, with the dashboard's guards.

    Cells where both values sit below ``factor * median(|EVEA|)`` of the
    method are 0 (numerical noise); cells beyond ``fold_cap_pct`` are NaN
    (the dashboard shows "—" there).
    """

    factor: float = 0.01
    fold_cap_pct: float = 1000.0

    def pct(self, ours: pd.DataFrame, ref: pd.DataFrame) -> pd.DataFrame:
        common = ours.index.intersection(ref.index)
        out: dict[str, pd.Series] = {}
        for method in ours.columns.intersection(ref.columns):
            o = ours.loc[common, method].astype(float)
            e = ref.loc[common, method].astype(float)
            nonzero = e.abs()[e.abs() > 0]
            floor = self.factor * float(nonzero.median()) if len(nonzero) else 0.0
            with np.errstate(divide="ignore", invalid="ignore"):
                p = 100.0 * (o - e) / e.abs()
            p[(o.abs() < floor) & (e.abs() < floor)] = 0.0
            p[p.abs() > self.fold_cap_pct] = np.nan
            p[~np.isfinite(p)] = np.nan
            out[method] = p
        return pd.DataFrame(out)


@dataclass(frozen=True)
class ProductNoteWriter:
    """Per-product notes for outlier cells a collision closes.

    ``base`` and each scenario frame hold signed %Δ vs EVEA (index = Code AGB,
    columns = method short ids). A cell gets a note when ``|base| >=
    threshold_pct`` and the best collision removes at least ``min_closed``
    of that gap.
    """

    threshold_pct: float = 30.0
    min_closed: float = 0.5

    def notes(
        self, base: pd.DataFrame, scenarios: Mapping[Collision, pd.DataFrame]
    ) -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {}
        for method in base.columns:
            col = base[method]
            for code, pct in col[col.abs() >= self.threshold_pct].items():
                best = self._best(code, method, pct, scenarios)
                if best is None:
                    continue
                collision, after = best
                out.setdefault(str(code), {})[method] = self._text(collision, pct, after)
        return out

    def _best(
        self,
        code: str,
        method: str,
        pct: float,
        scenarios: Mapping[Collision, pd.DataFrame],
    ) -> tuple[Collision, float] | None:
        best: tuple[Collision, float] | None = None
        for collision, frame in scenarios.items():
            if code not in frame.index or method not in frame.columns:
                continue
            after = float(frame.at[code, method])
            if not np.isfinite(after):
                continue
            closed = (abs(pct) - abs(after)) / abs(pct)
            if closed >= self.min_closed and (best is None or abs(after) < abs(best[1])):
                best = (collision, after)
        return best

    @staticmethod
    def _text(collision: Collision, pct: float, after: float) -> str:
        return (
            f"EVEA's library entry '{collision.sp_name}' holds the ecoinvent dataset "
            f"'{collision.actual_label}' instead of '{collision.intended_label}', which this "
            f"recipe references by name. Scoring with the dataset EVEA used moves this cell "
            f"from {round(pct):+d}% to {round(after):+d}%: the gap is a data defect in "
            f"EVEA's library, not in this pipeline."
        )
