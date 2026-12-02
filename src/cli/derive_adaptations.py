"""``dds-derive-adaptations`` — write the recipes of the adapted datasets.

Maintainer-side: needs ADEME's full export (``source/AGB40_WO_EI.CSV``),
the ecoinvent snapshot and the built registry. Compares every
``Adapted from Ecoinvent`` block with the ecoinvent activity it starts
from and writes ``source/agribalyse-4.0-adapted-processes.json``: what
ADEME changed, and no ecoinvent amount.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import ClassVar

import pandas as pd

from cli._base import BaseCli
from matching.ecoinvent_catalog import EcoinventCatalog
from registry.registry import MappingRegistry
from scoring.ecoinvent_exchanges import EcoinventExchangesIngester
from transforms.adaptation_deriver import AdaptationDeriver


class DeriveAdaptationsCli(BaseCli):
    PROG: ClassVar[str] = "cli.derive_adaptations"
    DESCRIPTION: ClassVar[str] = (
        "Compare the 'Adapted from Ecoinvent' blocks of the full SimaPro export with "
        "their ecoinvent source and write ADEME's changes, without ecoinvent amounts."
    )

    @classmethod
    def parser(cls) -> argparse.ArgumentParser:
        p = super().parser()
        p.add_argument(
            "--full-csv",
            type=Path,
            default=None,
            help="Full SimaPro export (default: source/AGB40_WO_EI.CSV).",
        )
        p.add_argument(
            "--max-explicit-share",
            type=float,
            default=AdaptationDeriver.max_explicit_share,
            help="No recipe for a block when more than this share of its lines "
            "would be written with their amounts.",
        )
        return p

    def execute(self, args: argparse.Namespace) -> None:
        settings = self.settings
        paths = settings.paths
        deriver = AdaptationDeriver(
            catalog=EcoinventCatalog.load(paths.registry_ecoinvent_catalog),
            ei_db=settings.ecoinvent_db_name,
            exchanges=EcoinventExchangesIngester._normalise_waste_signs(
                pd.read_parquet(paths.ecoinvent_exchanges_parquet)
            ),
            flows=self._flows(),
            unit_converter=MappingRegistry.load(settings).unit_converter,
            max_explicit_share=args.max_explicit_share,
            agribalyse_version=settings.agribalyse_version,
            own_values=self._own_values(),
            deleted=self._deleted(),
            mixes=self._mixes(),
            aggregated=self._aggregated(),
            flow_names=self._flow_names(),
        )
        recipes = deriver.derive((args.full_csv or paths.agribalyse_csv).read_bytes())
        recipes.dump(paths.adapted_processes_json)
        print(
            f"{len(recipes.recipes)} recipes, {len(recipes.not_rebuilt)} adapted datasets "
            f"without one."
        )
        for key, value in recipes.extra["summary"].items():
            print(f"  {key}: {value}")
        print(f"Wrote {paths.adapted_processes_json}")

    def _aggregated(self) -> dict[str, dict]:
        path = self.settings.paths.adapted_aggregated_json
        if not path.exists():
            return {}
        payload = json.loads(path.read_text(encoding="utf-8"))
        return {row["identifier"]: row for row in payload["entries"]}

    def _flow_names(self) -> dict[str, str]:
        catalog = pd.read_parquet(
            self.settings.paths.registry_biosphere_catalog, columns=["database", "code", "name"]
        )
        catalog = catalog[catalog["database"] == self.settings.resolved_biosphere_db_name]
        return dict(zip(catalog["code"].astype(str), catalog["name"].astype(str), strict=True))

    def _mixes(self) -> dict[str, dict]:
        path = self.settings.paths.adapted_mixes_json
        if not path.exists():
            return {}
        payload = json.loads(path.read_text(encoding="utf-8"))
        return {row["identifier"]: row for row in payload["entries"]}

    def _deleted(self) -> frozenset[str]:
        payload = json.loads(
            self.settings.paths.delete_aggregated_processes_json.read_text(encoding="utf-8")
        )
        return frozenset(row["source"]["identifier"] for row in payload["delete"])

    def _own_values(self) -> frozenset[str]:
        path = self.settings.paths.adapted_own_values_json
        if not path.exists():
            return frozenset()
        payload = json.loads(path.read_text(encoding="utf-8"))
        return frozenset(row["identifier"] for row in payload["entries"])

    def _flows(self) -> dict[str, tuple[str, str]]:
        """Elementary flow code → ``(top compartment, unit)`` of the ecoinvent biosphere."""
        catalog = pd.read_parquet(
            self.settings.paths.registry_biosphere_catalog,
            columns=["database", "code", "categories", "unit"],
        )
        catalog = catalog[catalog["database"] == self.settings.resolved_biosphere_db_name]
        return {
            str(row.code): (
                str(row.categories[0]).lower() if len(row.categories) > 0 else "",
                str(row.unit),
            )
            for row in catalog.itertuples(index=False)
        }


def main() -> int:
    return DeriveAdaptationsCli().run()


if __name__ == "__main__":
    sys.exit(main())
