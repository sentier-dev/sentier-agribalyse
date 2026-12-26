"""``MetadataEmitter`` — importer-sufficient metadata + manifest + examples.

Writes ``metadata/{activities,products,biosphere}.parquet``,
``metadata/{methods,parity_samples}.json``, ``metadata/manifest.json``, and the
self-contained ``run_example.py`` + ``README.md`` into the output root.

The activities and biosphere tables are **load-bearing** for
``import_into_brightway.py``: every technosphere column is fully resolved to
``(database, code, name, unit, location, reference_product)`` plus the
``production_product_id`` (the reference-product row that pins its production
exchange), and every biosphere row carries its ``(database, code)`` key. The
emit fails loudly if any column cannot be named, because a nameless column would
produce an unusable Brightway database rather than a silently degraded one.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from bw_export.bw_node_types import ActivityMeta, BioMeta
from bw_export.correction_embedder import EmbeddedInventory
from bw_export.datapackage_writer import WriteResult
from bw_export.export_labels import ExportLabels
from config import Settings
from scoring.method_slug import MethodSlug

# Resolver callables: integer id -> resolved metadata. Supplied by the caller
# (``CatalogKeyResolver`` in production, plain lambdas in tests) so the emitter
# stays free of catalog/pandas concerns.
ActivityResolver = Callable[[int], ActivityMeta]
BioResolver = Callable[[int], BioMeta]

_CATEGORY_SEP = "::"

_RUN_EXAMPLE = '''\
"""Compute one LCIA score from the exported datapackages.

Requires only: pip install bw_processing bw2calc pandas pyarrow
(add pypardiso for much faster solves)
Run from inside this folder: python run_example.py
"""
from pathlib import Path
import json

import pandas as pd
import bw_processing as bwp
import bw2calc as bc

HERE = Path(__file__).parent
methods = json.loads((HERE / "metadata" / "methods.json").read_text())
products = pd.read_parquet(HERE / "metadata" / "products.parquet")

# Pick the first product and the first method as a demo.
row = products.iloc[0]
product_id = int(row["product_id"])
method = methods["methods"][0]

inv = bwp.load_datapackage(bwp.generic_directory_filesystem(dirpath=HERE / "inventory"))
mdp = bwp.load_datapackage(bwp.generic_directory_filesystem(dirpath=HERE / method["path"]))
lca = bc.LCA({product_id: 1.0}, data_objs=[inv, mdp])
lca.lci()
lca.lcia()
print(f"{row.get('name')!r} | {method['key']} = {lca.score:.6g}")
'''

# Rendered by ``_render``: every ``{{name}}`` token is filled from ExportLabels
# or counted at emit time. Plain ``str.format`` is unusable here because the
# embedded Python snippet carries its own braces.
_README_TEMPLATE = """\
# Brightway export

The {{system}} system you built locally with
{{package_name}} (`dds-build-bw-package`), in two ready-to-use shapes:

1. **`bw_processing` datapackages** (`inventory/`, `methods/`) — score directly
   with stock `bw2calc`, no import step, no project.
2. **A one-shot importer** (`import_into_brightway.py`) — build a named
   `bw2data` project + database you can open in Activity Browser.

## A. Score directly with bw2calc

    pip install bw_processing bw2calc pandas pyarrow
    python run_example.py

Or in your own code:
```python
import bw_processing as bwp
import bw2calc as bc

inv = bwp.load_datapackage(bwp.generic_directory_filesystem(dirpath="inventory"))
method = bwp.load_datapackage(bwp.generic_directory_filesystem(dirpath="methods/<slug>"))
lca = bc.LCA({product_id: 1.0}, data_objs=[inv, method])
lca.lci(); lca.lcia()
print(lca.score)
```

The demand is keyed by the **product id** directly — look it up in
`metadata/products.parquet` (column `product_id`). It names every product: an
AGRIBALYSE product by its own name, an ecoinvent product by its reference
product, with the `location` and the name (`activity_name`) of the activity
that produces it. `metadata/methods.json` lists
method keys and datapackage paths. The AWARE water-use correction is embedded as
a synthetic biosphere flow (flagged in `metadata/biosphere.parquet`), so scores
match the pipeline's backtested numbers exactly. `pip install pypardiso` is
strongly recommended: plain scipy works but each solve takes ~20s on this
~42k-activity system vs ~2s with pypardiso.

## B. Import into Brightway / Activity Browser

Run the importer **inside the same Python environment where Brightway (or
Activity Browser) is installed** — it writes into *your* Brightway data
directory, so it needs *your* `bw2data`. It works on both Brightway generations
(legacy `bw2data` 3.x and `bw2data` 4.x / bw2.5) and installs nothing itself.
Besides `bw2data` and `bw2calc` it needs pandas and a parquet engine (pyarrow).

    # activate the env that has Activity Browser / Brightway, then:
    conda install pyarrow          # once; a fresh Activity Browser env has pandas
                                   # but no parquet engine
    python import_into_brightway.py --verify 3

In a plain virtualenv, install pyarrow with pip. Legacy `bw2data` 3.x uses
`np.NaN`, which NumPy 2 removed, but does not cap NumPy; pyarrow 26 needs NumPy 2
without declaring it. A legacy environment therefore needs both pinned:

    pip install "numpy<2" "pyarrow<26"   # legacy bw2data 3.x
    pip install pyarrow                  # bw2data 4.x / bw2.5

This creates a project (default `{{project_name}}`) with two databases — the
activities database and its biosphere — and the {{n_methods}} EF v{{ef_version}} {{methods_word}}, then
re-scores a few products with your own `bw2calc` to confirm parity. Open
Activity Browser and select the `{{project_name}}` project.

Options:

| Flag | Default | Meaning |
|------|---------|---------|
| `--project NAME` | `{{project_name}}` (or `$BW_PROJECT`) | Target bw2data project. |
| `--brightway-dir PATH` | bw2data default (or `$BRIGHTWAY2_DIR`) | Where the project is stored. |
| `--verify N` / `--no-verify` | `--verify 3` | Re-score N products against `metadata/parity_samples.json`. |
| `--overwrite` | off | Replace the databases if the project already has them. |
| `--bundle-dir PATH` | the importer's own folder | Location of `inventory/`, `methods/`, `metadata/`. |

Flags win over the environment; the environment (or a `.env` file next to the
importer) wins over the defaults. `.env` keys: `BRIGHTWAY2_DIR`, `BW_PROJECT`.

Notes on `--verify`:

- `pypardiso` in the Brightway environment makes it much faster (~2s vs ~20s
  per product with plain scipy). If pypardiso reports it cannot find
  `mkl_rt`, install the `mkl` wheel into the same environment or point
  `PYPARDISO_MKL_RT` at a `libmkl_rt` shared library.
- The verify tolerance is `1e-6` (not tighter) because `bw2data` processes
  imported exchange amounts into float32 arrays: scores recomputed through a
  bw2data project carry ~1e-7 relative quantization on both Brightway
  generations. Scoring the shipped datapackages directly (option A) is exact
  to float64 (~1e-15).

## Licence

This export contains ecoinvent {{ecoinvent_version}} numerical values, composed locally from
data you downloaded under **your own ecoinvent licence**. It is for your use
under that licence and **must not be redistributed**. See the
{{package_name}} `BOOTSTRAP.md` and the ecoinvent EULA.
"""


def _render(template: str, fields: dict[str, str]) -> str:
    """Fill ``{{name}}`` tokens; fail loudly on an unknown or leftover token."""
    out = template
    for name, value in fields.items():
        out = out.replace("{{" + name + "}}", value)
    leftover = re.search(r"\{\{[a-z_]+\}\}", out)
    if leftover is not None:
        raise KeyError(f"README template token {leftover.group()} has no value")
    return out


def _render_readme(labels: ExportLabels, n_methods: int) -> str:
    return _render(
        _README_TEMPLATE,
        {
            "system": labels.system,
            "package_name": labels.package_name,
            "project_name": labels.project_name,
            "ecoinvent_version": labels.ecoinvent_version,
            "ef_version": labels.ef_version,
            "n_methods": str(n_methods),
            "methods_word": "method" if n_methods == 1 else "methods",
        },
    )


@dataclass(frozen=True)
class MetadataEmitter:
    def emit(
        self,
        *,
        out_root: Path,
        embedded: EmbeddedInventory,
        written: WriteResult,
        activity_resolver: ActivityResolver,
        bio_resolver: BioResolver,
        product_catalog: pd.DataFrame,
        parity_scores: dict[int, dict[tuple[str, ...], float]],
        parity_tolerance: float,
        manifest_extra: dict[str, Any],
        parity: dict[str, Any],
        labels: ExportLabels | None = None,
    ) -> None:
        # The labels name the system in the README and manifest; callers that
        # do not pass them (tests, ad-hoc exports) get the configured defaults.
        labels = labels or ExportLabels.from_settings(Settings())
        out_root = Path(out_root)
        meta = out_root / "metadata"
        meta.mkdir(parents=True, exist_ok=True)

        col_idx_to_id = self._invert(embedded.technosphere_col_id_to_idx)
        row_idx_to_id = self._invert(embedded.technosphere_row_id_to_idx)
        # Matrix index i aligns product-row i with activity-column i: the
        # activity at column i produces the product at row i (its reference
        # product). That pairing is the only reliable way to tell a production
        # exchange from a technosphere input at import time, so ship it.
        production_for_col = {col_idx_to_id[i]: row_idx_to_id[i] for i in col_idx_to_id}

        self._emit_products(meta, written, product_catalog, production_for_col, activity_resolver)
        self._emit_activities(meta, col_idx_to_id, production_for_col, activity_resolver)
        self._emit_biosphere(meta, embedded, bio_resolver)
        methods_json = self._emit_methods(written, out_root)
        self._emit_parity_samples(meta, production_for_col, parity_scores, parity_tolerance)

        manifest = {
            **labels.manifest_fields(),
            **manifest_extra,
            "counts": {
                "n_activities": int(embedded.technosphere.shape[1]),
                "n_products": int(embedded.technosphere.shape[0]),
                "n_biosphere_flows": int(embedded.biosphere.shape[0]),
                "n_synthetic_correction_flows": len(embedded.synthetic_flow_ids),
                "n_methods": len(written.method_paths),
            },
            "parity": parity,
        }
        (meta / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))
        (meta / "methods.json").write_text(json.dumps(methods_json, indent=2))

        (out_root / "run_example.py").write_text(_RUN_EXAMPLE)
        (out_root / "README.md").write_text(_render_readme(labels, len(written.method_paths)))

    def _emit_products(
        self,
        meta: Path,
        written: WriteResult,
        product_catalog: pd.DataFrame,
        production_for_col: dict[int, int],
        activity_resolver: ActivityResolver,
    ) -> None:
        df = pd.DataFrame({"product_id": [int(p) for p in written.product_ids]})
        cols = [
            c
            for c in ("product_id", "name", "code", "database", "type", "unit")
            if c in product_catalog.columns
        ]
        cat = product_catalog[cols].copy()
        cat["product_id"] = cat["product_id"].astype("int64")
        df = df.merge(cat, on="product_id", how="left")
        for col in ("name", "code", "database", "type", "unit"):
            if col not in df.columns:
                df[col] = pd.NA
        # The product catalog holds the AGRIBALYSE products only. A background
        # (ecoinvent) product is named after the activity that produces it: its
        # reference product, unit and key, from the same ecoinvent catalog the
        # activity table reads. Every product gets the location and the name of
        # its producer: several ecoinvent activities make the same reference
        # product in the same location, so the location alone does not tell
        # their products apart, and the activity's name makes a row findable
        # without joining activities.parquet.
        producer = {int(pid): int(cid) for cid, pid in production_for_col.items()}
        names, codes, dbs, types, units, locations = [], [], [], [], [], []
        activity_names = []
        for row in df.itertuples(index=False):
            m = activity_resolver(producer[int(row.product_id)])
            known = not pd.isna(row.name) and str(row.name) != ""
            names.append(row.name if known else (m.reference_product or m.name))
            dbs.append(row.database if known else m.key[0])
            codes.append(row.code if known else m.key[1])
            types.append(row.type if known else "product")
            units.append(row.unit if known else m.unit)
            locations.append(m.location)
            activity_names.append(m.name)
        df["name"], df["database"], df["code"] = names, dbs, codes
        df["type"], df["unit"], df["location"] = types, units, locations
        df["activity_name"] = activity_names
        df = df.sort_values("product_id").reset_index(drop=True)
        self._assert_fully_named(df, ("name", "database", "code"), "products")
        df.to_parquet(meta / "products.parquet", index=False)

    def _emit_activities(
        self,
        meta: Path,
        col_idx_to_id: dict[int, int],
        production_for_col: dict[int, int],
        activity_resolver: ActivityResolver,
    ) -> None:
        rows = []
        for col_id in sorted(col_idx_to_id.values()):
            m = activity_resolver(col_id)
            rows.append(
                {
                    "col_id": int(col_id),
                    "name": m.name,
                    "unit": m.unit,
                    "location": m.location,
                    "reference_product": m.reference_product,
                    "database": m.key[0],
                    "code": m.key[1],
                    "production_product_id": int(production_for_col[col_id]),
                }
            )
        df = pd.DataFrame(rows).sort_values("col_id").reset_index(drop=True)
        self._assert_fully_named(df, ("name", "database", "code"), "activities")
        df.to_parquet(meta / "activities.parquet", index=False)

    def _emit_biosphere(
        self,
        meta: Path,
        embedded: EmbeddedInventory,
        bio_resolver: BioResolver,
    ) -> None:
        rows = []
        for bid in sorted(embedded.biosphere_row_id_to_idx):
            m = bio_resolver(bid)
            rows.append(
                {
                    "bioflow_id": int(bid),
                    "is_synthetic_correction": bool(m.is_synthetic_correction),
                    "name": m.name,
                    "categories": _CATEGORY_SEP.join(m.categories),
                    "unit": m.unit,
                    "database": m.key[0],
                    "code": m.key[1],
                }
            )
        df = pd.DataFrame(rows).sort_values("bioflow_id").reset_index(drop=True)
        self._assert_fully_named(df, ("database", "code"), "biosphere")
        df.to_parquet(meta / "biosphere.parquet", index=False)

    def _emit_methods(self, written: WriteResult, out_root: Path) -> dict:
        methods = []
        for method, path in written.method_paths.items():
            methods.append(
                {
                    "key": list(method),
                    "slug": MethodSlug.encode(method),
                    "path": str(Path(path).relative_to(out_root)),
                }
            )
        return {"methods": sorted(methods, key=lambda m: m["slug"]), "version": 1}

    def _emit_parity_samples(
        self,
        meta: Path,
        production_for_col: dict[int, int],
        parity_scores: dict[int, dict[tuple[str, ...], float]],
        tolerance: float,
    ) -> None:
        # product id -> the activity column that produces it (the one an AB user
        # actually computes on).
        product_to_activity = {pid: cid for cid, pid in production_for_col.items()}
        samples = []
        for pid in sorted(parity_scores):
            cid = product_to_activity.get(pid)
            if cid is None:
                continue
            scores = parity_scores[pid]
            samples.append(
                {
                    "product_id": int(pid),
                    "activity_col_id": int(cid),
                    "expected": [
                        [list(method), float(score)] for method, score in sorted(scores.items())
                    ],
                }
            )
        payload = {"version": 1, "tolerance": float(tolerance), "samples": samples}
        (meta / "parity_samples.json").write_text(json.dumps(payload, indent=2))

    @staticmethod
    def _assert_fully_named(df: pd.DataFrame, columns: tuple[str, ...], table: str) -> None:
        """Fail the build if any required column is null/empty for any row.

        A nameless or keyless node makes the imported Brightway database
        unusable (Activity Browser shows blank rows; keys collide). Better to
        fail the build than write a silently degraded export.
        """
        for col in columns:
            series = df[col]
            bad = series.isna() | (series.astype("string").str.len() == 0)
            n_bad = int(bad.sum())
            if n_bad:
                example = df.loc[bad].head(3).to_dict("records")
                raise ValueError(
                    f"{table}.parquet: {n_bad} row(s) have an empty/NA '{col}'. "
                    f"The export would import as unusable nodes. Examples: {example}"
                )

    @staticmethod
    def _invert(id_to_idx: dict[int, int]) -> dict[int, int]:
        """``{id: idx}`` -> ``{idx: id}``, asserting the index space is a bijection."""
        idx_to_id = {idx: node_id for node_id, idx in id_to_idx.items()}
        if len(idx_to_id) != len(id_to_idx):
            raise ValueError("Index map is not a bijection — duplicate matrix index.")
        return idx_to_id
