"""``dds-strip-ecoinvent`` — write the ecoinvent-free Agribalyse CSV.

Maintainer-side: needs ADEME's full export (``source/AGB40_WO_EI.CSV``).
Removes every ``Copied from Ecoinvent`` and ``Adapted from Ecoinvent``
process block as text and writes
``source/AGB40_ecoinvent_free.CSV.xz`` plus the manifest of removed
blocks. Fails if any process on the registry's deletion list survives.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import ClassVar

from cli._base import BaseCli
from transforms import EcoinventStripper


class StripEcoinventCli(BaseCli):
    PROG: ClassVar[str] = "cli.strip_ecoinvent"
    DESCRIPTION: ClassVar[str] = (
        "Strip the embedded ecoinvent copies from the full SimaPro export "
        "and write the committed ecoinvent-free CSV and its manifest."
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
        return p

    def execute(self, args: argparse.Namespace) -> None:
        paths = self.settings.paths
        listed = self._deletion_list() | self._additional()
        stripper = EcoinventStripper(
            required_identifiers=listed,
            strip_identifiers=listed,
            agribalyse_version=self.settings.agribalyse_version,
        )
        result = stripper.write(
            full_csv=args.full_csv or paths.agribalyse_csv,
            stripped_xz=paths.agribalyse_csv_ecoinvent_free_xz,
            manifest_json=paths.stripped_processes_json,
            unit_processes_json=paths.copied_unit_processes_json,
        )
        print(
            f"Removed {len(result.removed)} of {result.processes_total} process blocks; "
            f"{result.processes_kept} kept."
        )
        for marker, count in sorted(Counter(r.marker for r in result.removed).items()):
            print(f"  {count:>6}  {marker}")
        print(f"Wrote {paths.agribalyse_csv_ecoinvent_free_xz}")
        print(f"Wrote {paths.stripped_processes_json}")
        print(
            f"Wrote {paths.copied_unit_processes_json} "
            f"({len(result.unit_process_names)} unit-process names)"
        )

    def _additional(self) -> frozenset[str]:
        """Curated identifiers stripped although no rule selects them."""
        path = self.settings.paths.strip_additional_processes_json
        if not path.exists():
            return frozenset()
        payload = json.loads(path.read_text(encoding="utf-8"))
        return frozenset(row["identifier"] for row in payload["strip"])

    def _deletion_list(self) -> frozenset[str]:
        """Process identifiers of the aggregated ecoinvent copies (cross-check)."""
        payload = json.loads(
            self.settings.paths.delete_aggregated_processes_json.read_text(encoding="utf-8")
        )
        return frozenset(row["source"]["identifier"] for row in payload["delete"])


def main() -> int:
    return StripEcoinventCli().run()


if __name__ == "__main__":
    sys.exit(main())
