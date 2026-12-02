"""Unit tests for ``cli.snapshot_ecoinvent_catalogs`` — the bootstrap-time
writers for the two JSON snapshots that previously had no in-repo writer
(BOOTSTRAP.md §4a/§4b): activity nomenclature and biosphere flows.

The writers read a bw2data-shaped SQLite directly (pickled ``data`` blobs
in ``activitydataset``), mirroring ``snapshot_ecoinvent_exchanges`` — no
bw2data import. Output must match what ``EcoinventCatalogBuilder`` and
``BiosphereRegistryBuilder`` read, deterministically sorted.
"""

from __future__ import annotations

import json
import pickle
import sqlite3
from pathlib import Path

import pytest

from cli.snapshot_ecoinvent_catalogs import (
    Bw2SqliteNodeReader,
    EcoinventActivitiesSnapshotter,
    EcoinventBiosphereSnapshotter,
)

_ECOINVENT_DB = "ecoinvent-3.11-cutoff"
_BIOSPHERE_DB = "ecoinvent-3.11-biosphere"


@pytest.fixture()
def bw_sqlite(tmp_path: Path) -> Path:
    """A minimal bw2data-shaped SQLite with 2 activities + 2 bio flows."""
    path = tmp_path / "databases.db"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE activitydataset ("
            "id INTEGER PRIMARY KEY, data BLOB, code TEXT, database TEXT, "
            "location TEXT, name TEXT, product TEXT, type TEXT)"
        )
        rows = [
            (
                {
                    "name": "market for wheat",
                    "unit": "kilogram",
                    "location": "GLO",
                    "reference product": "wheat",
                },
                "bbb-uuid",
                _ECOINVENT_DB,
                "GLO",
                "market for wheat",
                "wheat",
                "process",
            ),
            (
                {
                    "name": "tap water production",
                    "unit": "kilogram",
                    "location": "FR",
                    "reference product": "tap water",
                },
                "aaa-uuid",
                _ECOINVENT_DB,
                "FR",
                "tap water production",
                "tap water",
                "process",
            ),
            (
                {
                    "name": "Carbon dioxide, fossil",
                    "unit": "kilogram",
                    "categories": ("air", "urban air close to ground"),
                    "CAS number": "000124-38-9",
                    "synonyms": ["CO2"],
                },
                "co2-uuid",
                _BIOSPHERE_DB,
                None,
                "Carbon dioxide, fossil",
                None,
                "emission",
            ),
            (
                {"name": "Ammonia", "unit": "kilogram", "categories": ("air",)},
                "nh3-uuid",
                _BIOSPHERE_DB,
                None,
                "Ammonia",
                None,
                "emission",
            ),
        ]
        for payload, code, db, loc, name, product, typ in rows:
            conn.execute(
                "INSERT INTO activitydataset (data, code, database, location, name, product, type)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (pickle.dumps(payload), code, db, loc, name, product, typ),
            )
    return path


class TestBw2SqliteNodeReader:
    def test_reads_only_the_requested_database(self, bw_sqlite: Path):
        nodes = Bw2SqliteNodeReader(sqlite_path=bw_sqlite, db_name=_ECOINVENT_DB).read_nodes()
        assert {n["code"] for n in nodes} == {"aaa-uuid", "bbb-uuid"}

    def test_missing_sqlite_raises_actionable_error(self, tmp_path: Path):
        reader = Bw2SqliteNodeReader(sqlite_path=tmp_path / "nope.db", db_name=_ECOINVENT_DB)
        with pytest.raises(FileNotFoundError, match=r"databases\.db"):
            reader.read_nodes()


class TestEcoinventActivitiesSnapshotter:
    def test_writes_reader_shaped_json_sorted_by_code(self, bw_sqlite: Path, tmp_path: Path):
        out = tmp_path / "activities.json"
        report = EcoinventActivitiesSnapshotter(
            reader=Bw2SqliteNodeReader(sqlite_path=bw_sqlite, db_name=_ECOINVENT_DB),
            output_path=out,
        ).snapshot()
        payload = json.loads(out.read_text())
        assert payload["db_name"] == _ECOINVENT_DB
        assert [a["code"] for a in payload["activities"]] == ["aaa-uuid", "bbb-uuid"]
        first = payload["activities"][0]
        assert first == {
            "code": "aaa-uuid",
            "name": "tap water production",
            "unit": "kilogram",
            "location": "FR",
            "reference_product": "tap water",
        }
        assert report["n_activities"] == 2

    def test_rebuild_is_byte_stable(self, bw_sqlite: Path, tmp_path: Path):
        outs = []
        for name in ("a.json", "b.json"):
            out = tmp_path / name
            EcoinventActivitiesSnapshotter(
                reader=Bw2SqliteNodeReader(sqlite_path=bw_sqlite, db_name=_ECOINVENT_DB),
                output_path=out,
            ).snapshot()
            outs.append(out.read_bytes())
        assert outs[0] == outs[1]


class TestEcoinventBiosphereSnapshotter:
    def test_writes_flows_json_with_optional_fields(self, bw_sqlite: Path, tmp_path: Path):
        out = tmp_path / "flows.json"
        report = EcoinventBiosphereSnapshotter(
            reader=Bw2SqliteNodeReader(sqlite_path=bw_sqlite, db_name=_BIOSPHERE_DB),
            output_path=out,
        ).snapshot()
        payload = json.loads(out.read_text())
        flows = payload["flows"]
        assert [f["code"] for f in flows] == ["co2-uuid", "nh3-uuid"]
        co2 = flows[0]
        assert co2["name"] == "Carbon dioxide, fossil"
        assert co2["categories"] == ["air", "urban air close to ground"]
        assert co2["cas"] == "000124-38-9"
        assert co2["synonyms"] == ["CO2"]
        nh3 = flows[1]
        assert nh3["cas"] is None
        assert nh3["synonyms"] == []
        assert report["n_flows"] == 2

    def test_flows_json_feeds_the_biosphere_registry_reader(self, bw_sqlite: Path, tmp_path: Path):
        """Contract check against the actual consumer's row shape."""
        out = tmp_path / "flows.json"
        EcoinventBiosphereSnapshotter(
            reader=Bw2SqliteNodeReader(sqlite_path=bw_sqlite, db_name=_BIOSPHERE_DB),
            output_path=out,
        ).snapshot()
        payload = json.loads(out.read_text())
        for flow in payload["flows"]:
            assert set(flow) == {"code", "name", "categories", "unit", "cas", "synonyms"}
