"""``dds-build-skeleton`` — produce the AGB-only skeleton for the bundle.

Wraps :class:`SkeletonExtractor`. Reads an existing scoring package
from ``cache/scoring_packages/<hash>/``, writes the skeleton (with
ecoinvent columns and the processes rebuilt from ecoinvent zeroed, and
``ecoinvent_slot_cols.json``, ``rebuilt_slot_index.parquet`` and the
checked, amount-free ``rebuilt_recipe.parquet`` emitted) to
``<bundle-root>/skeleton/<hash>/``. ``--with-ecoinvent-slot-index`` also
writes ``ecoinvent_slot_index.parquet`` (ecoinvent's code, name and location
for each ecoinvent column), for debugging only.
The recipe is checked against the licensed snapshot in ``source/``.
Database names, the manifest, the recipes of the adapted datasets and the
snapshot are those of the release (``--agribalyse-version``).

Run AFTER ``dds-link-all`` produced a verified scoring package.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

from cli._base import BaseCli
from config import Settings
from core.logging import Logging
from scoring.skeleton_extractor import SkeletonExtractor


@dataclass
class BuildSkeletonCli(BaseCli):
    """CLI that extracts a skeleton and its slot lists from a cached scoring
    package and writes it under the customer-bundle's ``skeleton/`` root."""

    PROG: ClassVar[str] = "dds-build-skeleton"
    DESCRIPTION: ClassVar[str] = (
        "Strip ecoinvent IP out of a built scoring package and emit the "
        "AGB-only skeleton consumed by sentier_agribalyse-bundle."
    )

    settings: Settings = field(default_factory=Settings)

    @classmethod
    def parser(cls) -> argparse.ArgumentParser:
        p = super().parser()
        p.add_argument(
            "--content-hash",
            required=True,
            help="Content hash of the source scoring package under cache/scoring_packages/.",
        )
        p.add_argument(
            "--bundle-root",
            type=Path,
            required=True,
            help="Root of the sentier_agribalyse-bundle checkout (skeleton/ will be written there).",
        )
        p.add_argument(
            "--with-ecoinvent-slot-index",
            action="store_true",
            help=(
                "Also write ecoinvent_slot_index.parquet (code, name and location of the "
                "activity behind each ecoinvent column). For debugging: no filler reads it, "
                "and it puts ecoinvent's metadata into the skeleton."
            ),
        )
        return p

    def execute(self, args: argparse.Namespace) -> None:
        log = Logging.get(self.PROG)
        paths = self.settings.paths
        source = paths.scoring_packages_root / args.content_hash
        if not source.exists():
            raise FileNotFoundError(
                f"Source scoring package not found at {source}. "
                f"Run dds-link-all first to materialise it."
            )
        bundle_root = args.bundle_root.resolve()
        if not bundle_root.exists():
            raise FileNotFoundError(f"Bundle root does not exist: {bundle_root}")
        output = bundle_root / "skeleton" / args.content_hash
        output.parent.mkdir(parents=True, exist_ok=True)

        extractor = SkeletonExtractor(
            ecoinvent_catalog_path=paths.registry_ecoinvent_catalog,
            agribalyse_database=self.settings.resolved_agribalyse_db_name,
            ecoinvent_database=self.settings.ecoinvent_db_name,
            stripped_processes_path=paths.stripped_processes_json,
            adapted_processes_path=paths.adapted_processes_json,
            full_csv_name=paths.agribalyse_csv.name,
            ecoinvent_exchanges_path=paths.ecoinvent_exchanges_parquet,
            write_ecoinvent_slot_index=args.with_ecoinvent_slot_index,
        )
        extractor.extract(source_dir=source, output_dir=output)
        log.info("skeleton.cli.done", source=str(source), output=str(output))


def main() -> int:
    return BuildSkeletonCli().run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
