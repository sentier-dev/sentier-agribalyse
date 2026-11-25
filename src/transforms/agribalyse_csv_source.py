"""``AgribalyseCsvSource`` — which SimaPro CSV the pipeline reads.

Two variants of the Agribalyse 3.2 export exist:

* ``full`` — ``source/AGB32_final.CSV``, ADEME's export with the embedded
  ecoinvent copies. Local-only, never committed.
* ``ecoinvent-free`` — ``source/AGB32_ecoinvent_free.CSV.xz``, the same
  export without the ``Copied from Ecoinvent`` and ``Adapted from
  Ecoinvent`` blocks (see
  ``EcoinventStripper``). Committed, so a clone runs with only an
  ecoinvent licence.

The full export wins when it is present, so results of existing local
set-ups do not move. Otherwise the committed file is decompressed once
into ``cache/``, and the recipes of ADEME's adapted datasets
(``AdaptedRecipes``) are appended to it as process blocks holding ADEME's
own lines; ``AdaptedRebuilder`` completes them from the user's ecoinvent.

``stamp()`` names the file a run reads, its size and a hash of the content
the parsed text is made from: the full export, or the archive together with
the recipes file. The importer's parse cache and the linked cache record it,
and the decompressed copy records the same hash, so a change of the recipes
alone forces a fresh copy, a fresh parse and a fresh link. Content, not
modification time: a checkout moves the time of an unchanged file, and a
rewrite within one tick of a coarse clock keeps it.
"""

from __future__ import annotations

import hashlib
import lzma
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from config import Settings
from core.logging import Logging
from transforms.adapted_recipes import AdaptedBlockRenderer, AdaptedRecipes
from transforms.simapro_blocks import SimaproBlockReader


class AgribalyseCsvMissingError(FileNotFoundError):
    """Neither variant of the Agribalyse CSV is on disk."""


@dataclass(frozen=True)
class AgribalyseCsvSource:
    settings: Settings

    FULL: ClassVar[str] = "full"
    ECOINVENT_FREE: ClassVar[str] = "ecoinvent-free"

    @property
    def _log(self) -> Any:
        return Logging.get(__name__)

    @property
    def variant(self) -> str | None:
        paths = self.settings.paths
        if paths.agribalyse_csv.exists():
            return self.FULL
        if paths.agribalyse_csv_ecoinvent_free_xz.exists():
            return self.ECOINVENT_FREE
        return None

    def stamp(self) -> tuple[str, str, int, str] | None:
        """``(variant, file name, size, sha256)`` of what the run reads, or
        ``None`` when no CSV is on disk. The hash covers every file the parsed
        text is made from (``_inputs``); name and size are the first one's."""
        inputs = self._inputs()
        if not inputs:
            return None
        return (self.variant, inputs[0].name, inputs[0].stat().st_size, self._digest(inputs))

    def _inputs(self) -> tuple[Path, ...]:
        """The files the parsed text is made from, the CSV or its archive first."""
        paths = self.settings.paths
        variant = self.variant
        if variant == self.FULL:
            return (paths.agribalyse_csv,)
        if variant == self.ECOINVENT_FREE:
            recipes = paths.adapted_processes_json
            return (
                paths.agribalyse_csv_ecoinvent_free_xz,
                *((recipes,) if recipes.exists() else ()),
            )
        return ()

    @classmethod
    def _digest(cls, files: tuple[Path, ...]) -> str:
        """The sha256 of one file; of several, the sha256 of their sha256s in order."""
        digests = [cls._sha256(path) for path in files]
        if len(digests) == 1:
            return digests[0]
        return hashlib.sha256("\n".join(digests).encode("ascii")).hexdigest()

    @staticmethod
    def _sha256(path: Path) -> str:
        with path.open("rb") as fh:
            return hashlib.file_digest(fh, "sha256").hexdigest()

    def path(self) -> Path:
        """The CSV to parse. Decompresses the committed file when needed."""
        paths = self.settings.paths
        variant = self.variant
        if variant == self.FULL:
            return paths.agribalyse_csv
        if variant == self.ECOINVENT_FREE:
            return self._decompressed()
        raise AgribalyseCsvMissingError(
            f"No Agribalyse CSV found: expected {paths.agribalyse_csv_ecoinvent_free_xz.name} "
            f"(shipped with the repository) or {paths.agribalyse_csv.name} (ADEME's full "
            f"export) in {paths.source}."
        )

    def describe(self) -> dict[str, str | None]:
        """Run-report payload: which variant and which file fed the run."""
        paths = self.settings.paths
        variant = self.variant
        names = {
            self.FULL: paths.agribalyse_csv.name,
            self.ECOINVENT_FREE: paths.agribalyse_csv_ecoinvent_free_xz.name,
        }
        recipes = (
            len(AdaptedRecipes.load(paths.adapted_processes_json).recipes)
            if variant == self.ECOINVENT_FREE
            else 0
        )
        return {
            "variant": variant,
            "file": names.get(variant) if variant else None,
            "adapted_recipes": recipes,
        }

    def _with_adapted_blocks(self, raw: bytes) -> bytes:
        """``raw`` with one process block per adapted-dataset recipe, placed
        after the last process block of the export."""
        recipes = AdaptedRecipes.load(self.settings.paths.adapted_processes_json)
        if not recipes.recipes:
            return raw
        newline = "\r\n" if b"\r\n" in raw[:4096] else "\n"
        blocks = AdaptedBlockRenderer(newline=newline).render(recipes)
        end = SimaproBlockReader().end_of_last_block(raw)
        return raw[:end] + blocks + raw[end:]

    def _decompressed(self) -> Path:
        paths = self.settings.paths
        xz = paths.agribalyse_csv_ecoinvent_free_xz
        out = paths.agribalyse_csv_ecoinvent_free_cache
        # Reused while it was made from the same archive and the same recipes.
        marker = out.with_name(out.name + ".sha256")
        digest = self._digest(self._inputs())
        if out.exists() and marker.exists() and marker.read_text().strip() == digest:
            return out
        out.parent.mkdir(parents=True, exist_ok=True)
        partial = out.with_suffix(out.suffix + ".partial")
        try:
            partial.write_bytes(self._with_adapted_blocks(lzma.decompress(xz.read_bytes())))
            os.replace(partial, out)
            marker.write_text(digest + "\n")
        finally:
            partial.unlink(missing_ok=True)
        self._log.info(
            "agribalyse_csv.decompressed", path=out.name, mb=round(out.stat().st_size / 1e6, 1)
        )
        return out
