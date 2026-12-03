"""``python -m cli.snapshot_ecoinvent_catalogs`` — bootstrap-time JSON dumps.

Writes the two ecoinvent snapshots that previously had no in-repo writer
(BOOTSTRAP.md §4a/§4b):

* ``source/ecoinvent-<v>-cutoff-activities.json`` — activity nomenclature,
  read by ``EcoinventCatalogBuilder._load_snapshot``.
* ``source/ecoinvent-<v>-biosphere-flows.json`` — elementary-flow
  nomenclature, read by ``BiosphereRegistryBuilder._rows_from_json``.

Like ``snapshot_ecoinvent_exchanges``, it reads a bw2data-shaped SQLite
directly (pickled ``data`` blobs in ``activitydataset``) — pure stdlib, no
bw2data import. Records are deterministically sorted so rebuilds are
byte-stable.

Both outputs are licensed ecoinvent nomenclature: gitignored, never commit.
"""

from __future__ import annotations

import argparse
import json
import pickle
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from cli._base import BaseCli
from core.logging import Logging


@dataclass(frozen=True)
class Bw2SqliteNodeReader:
    """Read every node of one ``database`` out of a bw2data SQLite.

    Returns one dict per node: ``code`` plus the unpickled ``data`` payload
    under ``payload``. Callers pick the fields they need.
    """

    sqlite_path: Path
    db_name: str

    def read_nodes(self) -> list[dict[str, Any]]:
        if not self.sqlite_path.exists():
            raise FileNotFoundError(
                f"Brightway SQLite not found: {self.sqlite_path}. "
                f"This snapshotter is bootstrap-only — point it at the "
                f"`databases.db` of a project that already loaded ecoinvent."
            )
        with sqlite3.connect(self.sqlite_path) as conn:
            rows = conn.execute(
                "SELECT code, data FROM activitydataset WHERE database = ?",
                (self.db_name,),
            ).fetchall()
        return [{"code": code, "payload": pickle.loads(blob)} for code, blob in rows]


@dataclass(frozen=True)
class EcoinventActivitiesSnapshotter:
    """§4a writer — activity nomenclature in the catalog reader's shape."""

    reader: Bw2SqliteNodeReader
    output_path: Path

    def snapshot(self) -> dict[str, Any]:
        activities = sorted(
            (self._activity_for(node) for node in self.reader.read_nodes()),
            key=lambda a: a["code"],
        )
        payload = {"db_name": self.reader.db_name, "activities": activities}
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.output_path.write_text(json.dumps(payload, indent=1, sort_keys=True))
        return {"n_activities": len(activities), "path": str(self.output_path)}

    @staticmethod
    def _activity_for(node: dict[str, Any]) -> dict[str, Any]:
        p = node["payload"]
        return {
            "code": str(node["code"]),
            "name": str(p.get("name", "") or ""),
            "unit": str(p.get("unit", "") or ""),
            "location": str(p.get("location", "") or ""),
            "reference_product": str(
                p.get("reference product") or p.get("reference_product") or ""
            ),
        }


@dataclass(frozen=True)
class EcoinventBiosphereSnapshotter:
    """§4b writer — elementary-flow nomenclature in the registry reader's shape."""

    reader: Bw2SqliteNodeReader
    output_path: Path

    def snapshot(self) -> dict[str, Any]:
        flows = sorted(
            (self._flow_for(node) for node in self.reader.read_nodes()),
            key=lambda f: f["code"],
        )
        payload = {"flows": flows}
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.output_path.write_text(json.dumps(payload, indent=1, sort_keys=True))
        return {"n_flows": len(flows), "path": str(self.output_path)}

    @staticmethod
    def _flow_for(node: dict[str, Any]) -> dict[str, Any]:
        p = node["payload"]
        cas = p.get("CAS number") or p.get("cas")
        return {
            "code": str(node["code"]),
            "name": str(p.get("name", "") or ""),
            "categories": [str(c) for c in (p.get("categories") or ())],
            "unit": str(p.get("unit", "") or ""),
            "cas": str(cas) if cas else None,
            "synonyms": [str(s) for s in (p.get("synonyms") or ())],
        }


@dataclass
class SnapshotEcoinventCatalogsCli(BaseCli):
    PROG: ClassVar[str] = "cli.snapshot_ecoinvent_catalogs"
    DESCRIPTION: ClassVar[str] = (
        "One-time bootstrap dump of ecoinvent activity + biosphere nomenclature "
        "from a bw2data SQLite to the source/ JSON snapshots (no bw2data dep)."
    )

    @classmethod
    def parser(cls) -> argparse.ArgumentParser:
        p = super().parser()
        p.add_argument(
            "--sqlite",
            type=Path,
            required=True,
            help="Path to a bw2data project's lci/databases.db.",
        )
        p.add_argument(
            "--activities-db",
            default=None,
            help="Ecoinvent LCI database name (default: settings.ecoinvent_db_name).",
        )
        p.add_argument(
            "--biosphere-db",
            default=None,
            help="Ecoinvent biosphere database name "
            "(default: settings.resolved_biosphere_db_name).",
        )
        return p

    def execute(self, args: argparse.Namespace) -> None:
        log = Logging.get(self.PROG)
        s = self.settings
        activities_report = EcoinventActivitiesSnapshotter(
            reader=Bw2SqliteNodeReader(
                sqlite_path=args.sqlite,
                db_name=args.activities_db or s.ecoinvent_db_name,
            ),
            output_path=s.paths.ecoinvent_activities_json,
        ).snapshot()
        log.info("ecoinvent.activities.snapshot", **activities_report)
        biosphere_report = EcoinventBiosphereSnapshotter(
            reader=Bw2SqliteNodeReader(
                sqlite_path=args.sqlite,
                db_name=args.biosphere_db or s.resolved_biosphere_db_name,
            ),
            output_path=s.paths.ecoinvent_biosphere_flows_json,
        ).snapshot()
        log.info("ecoinvent.biosphere.snapshot", **biosphere_report)
        print(
            json.dumps(
                {"activities": activities_report, "biosphere": biosphere_report},
                indent=2,
                sort_keys=True,
            )
        )


def main() -> int:
    return SnapshotEcoinventCatalogsCli().run()


if __name__ == "__main__":
    sys.exit(main())
