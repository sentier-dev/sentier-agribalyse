# BOOTSTRAP.md — regenerating the ecoinvent-derived working data

This repository **does not ship any proprietary ecoinvent data**. To keep it
publishable under the ecoinvent EULA (v3, 2022-04-01), the following derived
artifacts are gitignored and must be regenerated locally by a **licensed
ecoinvent user** from their own credentials:

| Path | Content |
|---|---|
| `source/ecoinvent-3.11-cutoff-exchanges.parquet` | LCI exchange amounts (Data Points) |
| `source/ecoinvent-3.11-cutoff-activities.json` | activity nomenclature (name / location / reference product / code) |
| `source/ecoinvent-3.11-biosphere-flows.json` | ecoinvent elementary-flow nomenclature |
| `source/ef-v31-methods.json` | EF v3.1 methods with CFs inherited against the ecoinvent biosphere |
| `registry/method_cfs/ecoinvent-3.11__*/` | per-method CF parquets keyed by ecoinvent biosphere UUID (rebuilt by `dds-build-registry`) |

> **⚠️ These regenerated files ARE licensed ecoinvent data. NEVER commit them.**
> `.gitignore` and the pre-commit guard (`.githooks/`, see step 6) block them,
> but the responsibility is yours. Publishing more than five (5) ecoinvent Data
> Points, or any ecoinvent nomenclature, breaches the EULA (§6.1 / §7 / §9,
> CHF 100,000 confidentiality penalty).

---

## 1. Prerequisites

- A valid **ecoinvent licence** and credentials in `.env`:

  ```dotenv
  ECOINVENT_USERNAME=your-username
  ECOINVENT_PASSWORD=your-password
  ```

  Get these from <https://ecoquery.ecoinvent.org/> after licence purchase.

- The **`[bootstrap]`** extra, which pulls in the import-only toolchain
  (`bw2io`, `bw2data`, `ecoinvent_interface`). These are **not** part of the
  runtime — the pipeline reads only `source/` + `registry/` artifacts once
  bootstrapped:

  ```bash
  pip install -e ".[bootstrap]"
  ```

---

## 2. Import ecoinvent 3.11 cutoff into a Brightway project

Use `bw2io.import_ecoinvent_release` with your credentials. This downloads the
release and populates a bw2data project (SQLite `databases.db` + the ecoinvent
biosphere). Run once:

```python
import os
import bw2data as bd
import bw2io as bi


def main():
    bd.projects.set_current("dds-bootstrap-40")
    bi.import_ecoinvent_release(
        version="3.11",
        system_model="cutoff",
        username=os.environ["ECOINVENT_USERNAME"],
        password=os.environ["ECOINVENT_PASSWORD"],
        use_mp=False,
    )
    # Confirm the database name the rest of the pipeline expects:
    assert "ecoinvent-3.11-cutoff" in bd.databases


if __name__ == "__main__":
    main()
```

Keep the `main()` wrapper and `use_mp=False`. bw2io defaults to
multiprocessing, and with the `spawn` start method (Windows, macOS) every
worker re-imports the main module, so module-level code re-runs the import
recursively. Single-process is a few minutes slower and works everywhere.

Note the on-disk location of that project's `databases.db` (bw2data prints the
project dir; the SQLite lives under `<project>/lci/databases.db`).

---

## 3. Regenerate `source/ecoinvent-3.11-cutoff-exchanges.parquet`

There **is** an in-repo, bw2data-free snapshotter for this one. Point it at the
SQLite from step 2:

```bash
dds-snapshot-ecoinvent-exchanges \
  --sqlite /path/to/<project>/lci/databases.db \
  --db-name ecoinvent-3.11-cutoff
```

It writes `source/ecoinvent-3.11-cutoff-exchanges.parquet`
(columns: `output_database, output_code, input_database, input_code, amount,
type`; deterministically sorted). Implementation:
[`src/cli/snapshot_ecoinvent_exchanges.py`](src/cli/snapshot_ecoinvent_exchanges.py).

---

## 4. Regenerate the three JSON snapshots (manual, one-time)

There is **no in-repo writer** for these yet — they were one-time extractions in
REFACTOR_FINAL phase F6. Reproduce them from the bw2data project (step 2) by
emitting JSON in the exact shapes the readers expect. Each writer must
deterministically sort its records so rebuilds are byte-stable.

### 4a. `source/ecoinvent-3.11-cutoff-activities.json`

Reader: [`src/matching/ecoinvent_catalog.py`](src/matching/ecoinvent_catalog.py)
(`EcoinventCatalogBuilder._load_snapshot` / `_row_for`).

```json
{
  "db_name": "ecoinvent-3.11-cutoff",
  "activities": [
    {
      "code": "<activity uuid>",
      "name": "<activity name>",
      "unit": "<reference unit>",
      "location": "<RoW | GLO | FR | ...>",
      "reference_product": "<reference product name>"
    }
  ]
}
```

Extract by iterating `bd.Database("ecoinvent-3.11-cutoff")`: each activity's
`code`, `name`, `unit`, `location`, and reference-product name (the
`production`/reference exchange). `reference product` (with a space) is also
accepted by the reader.

### 4b. `source/ecoinvent-3.11-biosphere-flows.json`

Reader: [`src/matching/bio_registry.py`](src/matching/bio_registry.py)
(`BiosphereRegistryBuilder._rows_from_json`).

```json
{
  "flows": [
    {
      "code": "<biosphere flow uuid>",
      "name": "<flow name>",
      "categories": ["<top>", "<sub>"],
      "unit": "<unit>",
      "cas": "<CAS or null>",
      "synonyms": ["<synonym>", "..."]
    }
  ]
}
```

A bare top-level JSON array is also accepted (the reader unwraps `flows` if
present, else treats the payload as the list). Extract by iterating the
ecoinvent biosphere database from step 2.

### 4c. `source/ef-v31-methods.json`

Reader: [`src/ef/cf_registry.py`](src/ef/cf_registry.py)
(`MethodCfsRegistryBuilder._load_methods_snapshot` / `_cfs_for_method`).

```json
{
  "ef_db_name": "<ef biosphere db name>",
  "methods": {
    "<slug label>": {
      "key": ["<m0>", "<m1>", "<method category>", "<indicator>"],
      "inherited_cfs": [
        { "db": "ecoinvent-3.9.1-biosphere", "code": "<flow uuid>", "amount": 0.0 }
      ]
    }
  }
}
```

`key` is the 4-tuple bw2data method key. `inherited_cfs` are the biosphere3 /
ecoinvent-biosphere CFs that the legacy `EfMethodAugmenter` preserved (the
non-`ef_db_name` entries). The authoritative JRC EF v3.1 CFs themselves come
from the kept public parquet (`source/EF-LCIAMethod_CF(EF-v3.1)__lciamethods_CF.parquet`);
this snapshot only carries the inherited biosphere-keyed CFs.

---

## 5. Rebuild the registry

With the four `source/` files in place, rebuild every registry parquet —
including `registry/method_cfs/ecoinvent-3.11__EF*/`:

```bash
dds-build-registry
```

Then run the pipeline as usual (pardiso solver, see the README):

```bash
dds-run-end-to-end --solver pardiso     # link + register LCIA + score a sample
```

---

## 6. Never re-commit the regenerated data

This applies equally to everything *derived* from the regenerated data —
including the Brightway export `bw_package/` written by
`dds-build-bw-package` after the pipeline has run (it embeds ecoinvent
LCI amounts).

The repo blocks these paths in two places:

1. `.gitignore` — the `ecoinvent EULA` block.
2. A pre-commit guard at `.githooks/pre-commit`, wired into the existing
   `pre-commit` framework as the `ecoinvent-eula-guard` hook. Activate once per
   clone (this also installs the ruff hooks):

   ```bash
   pip install pre-commit   # if not already present
   pre-commit install
   ```

   If you don't use the `pre-commit` framework, run the guard as a raw git hook
   instead: `git config core.hooksPath .githooks`. (Don't do both — `core.hooksPath`
   overrides `.git/hooks`, so `pre-commit install` would be bypassed.)

If `git add` ever stages one of the gitignored ecoinvent paths (e.g. via
`git add -f`), the guard aborts the commit. Do not override it.

---

## 7. AGB 4.0 specifics

### What ships and what is rebuilt

- **The AGRIBALYSE 4.0 inventories ship in the repository** as
  `source/AGB40_ecoinvent_free.CSV.xz` (data: ADEME, export prepared by EVEA).
  Every process block that is a copy of an ecoinvent dataset, or ADEME's
  adaptation of one, has been removed from it;
  `source/agribalyse-4.0-stripped-ecoinvent-processes.json` lists the removed
  blocks (identifier, type, rule, sha256; no names, no amounts).
- **The adapted datasets are rebuilt on your machine** by `dds-link-all`, from
  your ecoinvent snapshot and `source/agribalyse-4.0-adapted-processes.json`.
  That file holds ADEME's changes only: the ecoinvent activity a dataset starts
  from, the exchanges ADEME removed or drew from another provider, and ADEME's
  own lines. It holds no ecoinvent amount. Datasets it lists under
  `not_rebuilt` have no recipe yet; their consumers stay unlinked and are
  reported in `unlinked/technosphere_unlinked.json`.
- **The flow list** (`source/harmonised-flows-simple.json.gz`, Brightway Flows
  1.1.0, ODbL) is fetched from Zenodo by `dds-fetch-harmonised-flows` and
  checked against a pinned sha256.

### Bootstrap scripts

They replace the manual §4 extractions: `scripts/bootstrap_ecoinvent_311.py`
(the §2 snippet, ready to run: bw2io import into the `dds-bootstrap-40`
project), then `dds-snapshot-ecoinvent-catalogs` and
`dds-snapshot-ecoinvent-exchanges --db-name ecoinvent-3.11-cutoff` (both read
the project SQLite directly), then `scripts/snapshot_ef_methods.py` (§4c, the
EF v3.1 methods snapshot from the bw2io method pack).

### Maintainer side: producing the shipped files

Needs ADEME's full export without ecoinvent background at
`source/AGB40_WO_EI.CSV` (never committed; the guard refuses any uncompressed
CSV under `source/`). With that file present the pipeline reads it instead of
the shipped archive.

```bash
uv run dds-strip-ecoinvent        # the archive, its manifest, the names of the stripped extracts
uv run dds-derive-adaptations     # the recipes of the adapted datasets
uv run --extra test pytest tests/integration/test_ecoinvent_free_csv_shipped.py tests/integration/test_adapted_recipes_shipped.py
```

`dds-strip-ecoinvent` removes a block when its product line carries
`Copied from Ecoinvent` or `Adapted from Ecoinvent` (in the name or in the
library category), when its identifier is on the deletion list or in
`source/agribalyse-4.0-strip-additional-processes.json`, or when its comment
starts with `Original name from ecoinvent`. It refuses to write an archive in
which such a block is left. `scripts/scan_ecoinvent_overlap.py` compares what
is kept with a local ecoinvent snapshot.

`dds-derive-adaptations` reads two curated files:
`source/agribalyse-4.0-adapted-aggregated-datasets.json` (ADEME's stated
adaptation of each aggregated dataset, in terms of the inputs of the ecoinvent
activity it starts from) and `source/agribalyse-4.0-adapted-mixes.json`
(datasets that are ADEME's mix of other adapted datasets).

After a new export: `uv run dds-reset`, `uv run dds-link-all`, then
`uv run python scripts/derive_40_deletions.py` (the deletion artifacts are
keyed by SimaPro process identifier), `uv run dds-build-registry`, the two
commands above, and a second `dds-link-all`; check `unlinked/` before
`dds-backtest`. `scripts/derive_40_ademe_targets.py` regenerates
`source/randonneur_packages/agribalyse-4.0-ademe-technosphere-targets.json`
(SimaPro name to ecoinvent activity name, reference product and location; names
only) and needs the export with ecoinvent background, which only ADEME and
EVEA hold. The entries marked `forced` are 49 datasets that the AGRIBALYSE
library holds under another geography's name (`Biowaste {RoW}` holds the {IN}
market); ADEME's published results use that content, so the names are linked
to the dataset the library holds.

### Other notes

- **Derived correction artifacts** (committed, regenerate after snapshot
  refreshes): `scripts/derive_40_flowmap.py`, `scripts/derive_40_curated.py`,
  `scripts/derive_40_deletions.py`, `scripts/review_40_residuals.py`. All
  ratchet: rerunning never drops previously derived entries.
- **Seed the SimaPro CF cache** before `dds-compare-cfs`:
  `cp source/simapro-EF31-adapted-cfs.parquet cache/`.
- **Score views**: `dds-backtest --solver pardiso --workers 6` then
  `dds-build-score-views` write `dashboard/emissions.csv` and
  `dashboard/cross_version.csv`. The view against EVEA's results needs
  `source/Impacts AGB40 final.xlsx`, which is not distributed with the
  repository; without it that view stays empty.
