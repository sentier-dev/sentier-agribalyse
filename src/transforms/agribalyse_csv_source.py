"""``AgribalyseCsvSource`` — which SimaPro CSV the pipeline reads.

Two variants of each Agribalyse export exist (file names of the release,
``Paths``; here 4.0):

* ``full`` — ``source/AGB40_WO_EI.CSV``, ADEME's export with the embedded
  ecoinvent copies. Local-only, never committed.
* ``ecoinvent-free`` — ``source/AGB40_ecoinvent_free.CSV.xz``, the same
  export without the ``Copied from Ecoinvent`` and ``Adapted from
  Ecoinvent`` blocks (see
  ``EcoinventStripper``). Committed, so a clone runs with only an
  ecoinvent licence.

Under ``auto`` (``dds-link-all``'s default) the full export wins when it is
present, so results of existing local set-ups do not move. ``dds-link-all
--csv full|ecoinvent-free`` asks for one variant; the full export can then
stay in ``source/`` while the ecoinvent-free one is read. The committed file
is decompressed once into ``cache/``, and the recipes of ADEME's adapted
datasets (``AdaptedRecipes``) are appended to it as process blocks holding
ADEME's own lines; ``AdaptedRebuilder`` completes them from the user's
ecoinvent.

``dds-run-end-to-end --csv`` can also select the input when linking. Commands
that inherit the input (``Settings.agribalyse_csv is None``) follow the last
link's request. The link records its request in
``cache/<version>/agribalyse_csv_request.txt`` when it writes its linked
cache (``record_request``); without a record, ``auto`` applies.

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
from typing import Any

from config import Settings
from core.logging import Logging
from transforms.adapted_recipes import AdaptedBlockRenderer, AdaptedRecipes
from transforms.simapro_blocks import SimaproBlockReader


class AgribalyseCsvMissingError(FileNotFoundError):
    """Neither variant of the Agribalyse CSV is on disk."""


@dataclass(frozen=True)
class AgribalyseCsvSource:
    settings: Settings

    AUTO, FULL, ECOINVENT_FREE = Settings.AGRIBALYSE_CSV_CHOICES

    @property
    def _log(self) -> Any:
        return Logging.get(__name__)

    @property
    def requested(self) -> str:
        """``auto``, ``full`` or ``ecoinvent-free``: the request of this run,
        or, when it makes none, the last link's (``auto`` without a record)."""
        request = self.settings.agribalyse_csv
        if request is None:
            return self.last_link_request() or self.AUTO
        return Settings.checked_agribalyse_csv(request)

    @property
    def follows_last_link(self) -> bool:
        return self.settings.agribalyse_csv is None and self.last_link_request() is not None

    def last_link_request(self) -> str | None:
        """What the last link asked for, or ``None`` without a record."""
        record = self.settings.paths.agribalyse_csv_request
        try:
            request = record.read_text().strip()
        except FileNotFoundError:
            return None
        if request not in Settings.AGRIBALYSE_CSV_CHOICES:
            raise ValueError(
                f"{record} names no Agribalyse CSV ({request!r}); rerun dds-link-all "
                f"(it rewrites the file) or delete it."
            )
        return request

    def record_request(self) -> None:
        """Record this run's request for the commands that ask for none.
        Called when a link writes its linked cache."""
        record = self.settings.paths.agribalyse_csv_request
        record.parent.mkdir(parents=True, exist_ok=True)
        partial = record.with_name(record.name + ".partial")
        partial.write_text(self.requested + "\n")
        os.replace(partial, record)

    @property
    def variant(self) -> str | None:
        """The variant this run reads, or ``None`` when its file is missing."""
        request = self.requested
        files = self._files()
        candidates = (self.FULL, self.ECOINVENT_FREE) if request == self.AUTO else (request,)
        return next((v for v in candidates if files[v].exists()), None)

    def source_file(self) -> Path | None:
        """The file the run is fed from: the full CSV, or the committed archive
        (not its decompressed copy, which is a cache of it)."""
        variant = self.variant
        return self._files()[variant] if variant else None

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
        asked = f"--csv {self.requested}"
        if self.follows_last_link:
            asked = f"by the last link, which ran with {asked}"
        if self.requested == self.FULL:
            raise AgribalyseCsvMissingError(
                f"The full export was asked for ({asked}), but {paths.agribalyse_csv.name} "
                f"is not in {paths.source}."
            )
        if self.requested == self.ECOINVENT_FREE:
            raise AgribalyseCsvMissingError(
                f"The ecoinvent-free CSV was asked for ({asked}), but "
                f"{paths.agribalyse_csv_ecoinvent_free_xz.name} (shipped with the repository) "
                f"is not in {paths.source}."
            )
        raise AgribalyseCsvMissingError(
            f"No Agribalyse CSV found: expected {paths.agribalyse_csv_ecoinvent_free_xz.name} "
            f"(shipped with the repository) or {paths.agribalyse_csv.name} (ADEME's full "
            f"export) in {paths.source}."
        )

    def describe(self) -> dict[str, str | bool | int | None]:
        """Run-report payload: what was asked for (and whether that is the last
        link's request), which variant and file fed the run, and how many
        adapted-dataset recipes were appended to it."""
        variant = self.variant
        source = self.source_file()
        recipes = (
            len(AdaptedRecipes.load(self.settings.paths.adapted_processes_json).recipes)
            if variant == self.ECOINVENT_FREE
            else 0
        )
        return {
            "requested": self.requested,
            "follows_last_link": self.follows_last_link,
            "variant": variant,
            "file": source.name if source else None,
            "adapted_recipes": recipes,
        }

    def _files(self) -> dict[str, Path]:
        paths = self.settings.paths
        return {
            self.FULL: paths.agribalyse_csv,
            self.ECOINVENT_FREE: paths.agribalyse_csv_ecoinvent_free_xz,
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
