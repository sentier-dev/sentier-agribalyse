"""One-time bootstrap: dump the EF v3.1 method CFs to source/ecoinvent-3.11-ef-v31-methods.json.

Reads the ``ecoinvent-3.11``-namespaced EF v3.1 methods that
``import_ecoinvent_release`` installed into the bootstrap project and writes
the snapshot shape ``MethodCfRegistryBuilder._load_methods_snapshot``
expects (BOOTSTRAP.md §4c): every CF is keyed against the ecoinvent
biosphere, so all entries land in ``inherited_cfs``.

The output is licensed ecoinvent data (CFs inherited against the ecoinvent
biosphere): gitignored, never commit.
"""

import json
import re
import sys
from pathlib import Path

import bw2data as bd

PROJECT = "dds-bootstrap-40"
NAMESPACE = "ecoinvent-3.11"
METHOD_FAMILY = "EF v3.1"  # with long-term; the no-LT variants are skipped
EF_DB_NAME = "ef"
OUTPUT = Path(__file__).resolve().parents[1] / "source" / "ecoinvent-3.11-ef-v31-methods.json"


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


bd.projects.set_current(PROJECT)
keys = sorted(m for m in bd.methods if m[0] == NAMESPACE and m[1] == METHOD_FAMILY)
if not keys:
    sys.exit(f"no ({NAMESPACE}, {METHOD_FAMILY}) methods in project {PROJECT!r}")

methods: dict[str, dict] = {}
for key in keys:
    cfs = []
    for entry, amount in bd.Method(key).load():
        if isinstance(entry, (tuple, list)):
            db, code = entry[0], entry[1]
        else:  # bw2data 4.x may store integer node ids
            node = bd.get_node(id=entry)
            db, code = node["database"], node["code"]
        cfs.append({"db": str(db), "code": str(code), "amount": float(amount)})
    cfs.sort(key=lambda c: (c["db"], c["code"]))
    methods[slugify(f"{key[2]}--{key[3]}")] = {"key": list(key), "inherited_cfs": cfs}

payload = {"ef_db_name": EF_DB_NAME, "methods": methods}
OUTPUT.parent.mkdir(parents=True, exist_ok=True)
OUTPUT.write_text(json.dumps(payload, indent=1, sort_keys=True))
print(f"wrote {OUTPUT}")
print(
    f"methods: {len(methods)}, total CFs: {sum(len(m['inherited_cfs']) for m in methods.values())}"
)
