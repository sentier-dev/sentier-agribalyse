"""``BafuSource``: BAFU-2026 scored with the sentier-methods EF 3.1 factors.

The inventory comes from ``sentier-inventory`` through ``sentier-brightway``
(optional extra ``[bafu]``), which downloads sha256-pinned files of the
Sentier data repositories, links BAFU's flows to EF 3.1 and writes plain
files. ``BiosphereBridgeFetcher`` adds the one file that package does not
pin: the ecoinvent 3.11 to EF 3.1 flow bridge of ``sentier-mappings``.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

import pandas as pd


@dataclass(frozen=True)
class EfCategory:
    short: str
    method_id: str
    label: str


@dataclass(frozen=True)
class BafuSource:
    files_dir: Path
    data_root: Path | None = None
    """A local checkout root holding the Sentier data repos; ``None`` downloads
    the pinned files."""

    def ensure(self) -> Path:
        """Write the BAFU file-mode folder unless it is already there."""
        if not (self.files_dir / "manifest.json").exists():
            import sentier_brightway

            self.files_dir.parent.mkdir(parents=True, exist_ok=True)
            sentier_brightway.import_bafu_files(self.files_dir, data_root=self.data_root)
        return self.files_dir

    def categories(self) -> tuple[EfCategory, ...]:
        from sentier_brightway.backtest.categories import CATEGORIES

        return tuple(EfCategory(c.short, c.method_id, c.label) for c in CATEGORIES)

    def scores(self) -> pd.DataFrame:
        """``code, name, location, unit`` + one column per category short."""
        from sentier_brightway.backtest.categories import CATEGORIES
        from sentier_brightway.backtest.scorer import score_all

        result = score_all(self.ensure(), CATEGORIES)
        if result.missing_methods:
            raise RuntimeError(f"BAFU export lacks methods: {result.missing_methods}")
        return result.frame.drop(columns=["bw_id"])

    def factors(self) -> pd.DataFrame:
        return pd.read_parquet(self.ensure() / "registry" / "characterization-factors.parquet")

    def pins(self) -> list[dict[str, Any]]:
        manifest = json.loads((self.ensure() / "manifest.json").read_text())
        return list(manifest.get("sources", manifest.get("pins", [])))


class BridgeMismatchError(RuntimeError):
    """The flow bridge on disk or downloaded has an unexpected sha256."""


@dataclass(frozen=True)
class BiosphereBridgeFetcher:
    """Pinned download of ``ecoinvent-3.11-biosphere__ef-3.1/biosphere.json``.

    The file holds ecoinvent flow codes only (no names, no amounts); it is
    published under CC-BY-4.0 in sentier-mappings. Bump ``ref`` and ``sha256``
    together."""

    path: Path
    ref: str = "af78aadb25d10f8a97fc3d6c0f53158025ee6223"
    sha256: str = "777e609a8de8af9aad852a885c52d9bd20c6c0dfafefae1c1a620388bd996eae"
    opener: Callable[..., Any] = field(default=urllib.request.urlopen)

    REPO_PATH: ClassVar[str] = "data/ecoinvent-3.11-biosphere__ef-3.1/biosphere.json"
    USER_AGENT: ClassVar[str] = "sentier-agribalyse"

    @property
    def url(self) -> str:
        return (
            "https://raw.githubusercontent.com/sentier-dev/sentier-mappings/"
            f"{self.ref}/{self.REPO_PATH}"
        )

    def load(self) -> dict[str, tuple[str, float]]:
        """ecoinvent flow code -> (EF 3.1 flow code, EF units per ecoinvent unit).

        The second item is 1 except where the two lists count a flow in
        different units (energy carriers: kg or m3 in ecoinvent, MJ in EF)."""
        if not self.path.exists() or self._sha256(self.path.read_bytes()) != self.sha256:
            self._download()
        package = json.loads(self.path.read_text())
        return {
            entry["source"]["code"]: (
                entry["target"]["code"],
                float(entry.get("conversion_factor", 1.0)),
            )
            for entry in package["replace"]
        }

    def _download(self) -> None:
        request = urllib.request.Request(self.url, headers={"User-Agent": self.USER_AGENT})
        with self.opener(request) as response:
            data = response.read()
        found = self._sha256(data)
        if found != self.sha256:
            raise BridgeMismatchError(
                f"{self.url} has sha256 {found}, expected {self.sha256}. Nothing was written."
            )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        partial = self.path.with_suffix(".partial")
        partial.write_bytes(data)
        os.replace(partial, self.path)

    @staticmethod
    def _sha256(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()
