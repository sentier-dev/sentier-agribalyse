# BOOTSTRAP.md: regenerating the ecoinvent-derived working data

This repository **does not ship any licensed ecoinvent data**: no exchange
amounts (Data Points), no characterisation factors from ecoinvent's LCIA
implementation, and no build that embeds them, so it stays publishable under the
ecoinvent EULA (v3, 2022-04-01).

Names are a different matter. ecoinvent publishes the metadata used in its
datasets (activity names, products, elementary flows, geographies, units,
compartments) in its Data Glossary under the Open Database License (ODbL), with
individual entries under the Database Contents License
([archived copy](https://web.archive.org/web/20260911185012/https://glossary.ecoinvent.org/); the glossary host no longer resolves). A single name
can be cited freely; a substantial extract, such as a whole snapshot below, may
only be published under the ODbL with its notice.

The following artifacts are regenerated locally by a **licensed ecoinvent
user** from their own credentials. `<ei>` is the ecoinvent version of your
Agribalyse release: `3.9.1` for Agribalyse 3.2, `3.11` for Agribalyse 4.0.

| Path | Content | In git? |
|---|---|---|
| `source/ecoinvent-<ei>-cutoff-exchanges.parquet` | LCI exchange amounts (Data Points) | **licensed: never commit** |
| `source/ecoinvent-<ei>-ef-v31-methods.json` (a 3.9.1 clone may still hold it as `source/ef-v31-methods.json`) | EF v3.1 methods with CFs attached to the ecoinvent biosphere through ecoinvent's LCIA implementation | **licensed: never commit** |
| `registry/<version>/method_cfs/ecoinvent-<ei>__*/` | per-method CF parquets keyed by ecoinvent biosphere UUID (rebuilt by `dds-build-method-cfs-registry`) | **licensed: never commit** |
| `source/ecoinvent-<ei>-cutoff-activities.json` | dataset list (name / location / unit / reference product) plus bw2io's `code` (MD5 of ecoinvent's activity and product UUIDs), no amounts | **keep local**: the names are ODbL glossary data, but this list and `code` are not confirmed as published |
| `source/ecoinvent-<ei>-biosphere-flows.json` | elementary flows (UUID / name / compartment / unit / CAS / synonyms), no amounts | **ODbL, not EULA data**: ecoinvent Data Glossary content; the tracked `source/biosphere3-flows.json` holds the 3.9 version of this list. Ignored because it is regenerated, and the guard refuses it until this reading is confirmed |

> **⚠️ The files marked "licensed" or "keep local", the outputs built from them (section 5) and any built `bw_package/` must NEVER be committed.**
> `.gitignore` and the pre-commit guard (`.githooks/`, see section 5) block them,
> but the responsibility is yours. Publishing more than five (5) ecoinvent Data
> Points breaches the EULA (§6.1 / §7 / §9, CHF 100,000 confidentiality penalty).

The commands below work on Agribalyse 4.0 by default. For 3.2 add
`--agribalyse-version 3.2` to each, or set `DDS_AGRIBALYSE_VERSION=3.2` in
`.env`. The two releases need two ecoinvent versions; bootstrap each one you use.

---

## 1. Prerequisites

- A valid **ecoinvent licence** covering the version you need, and its
  credentials in `.env` at the repository root:

  ```dotenv
  ECOINVENT_USERNAME=your-username
  ECOINVENT_PASSWORD=your-password
  ```

  They are the login of <https://ecoquery.ecoinvent.org/>.

- The **`bootstrap`** extra, which pulls in the import-only toolchain
  (`bw2io`, `bw2data`, `ecoinvent_interface`). The pipeline itself never uses
  it:

  ```bash
  uv sync --extra pardiso --extra bootstrap
  ```

---

## 2. Bootstrap: one command

```bash
uv run dds-bootstrap-ecoinvent                             # Agribalyse 4.0: ecoinvent 3.11
uv run dds-bootstrap-ecoinvent --agribalyse-version 3.2    # Agribalyse 3.2: ecoinvent 3.9.1
```

It does two things:

1. downloads the ecoinvent cutoff release with your credentials and imports it
   into a private Brightway project under `cache/<version>/bootstrap-brightway/`
   (your own Brightway projects are not touched);
2. writes the four files of the table above under `source/`.

Count on five to fifteen minutes and 1.5 to 2 GB under `cache/`. Running it
again reuses the imported project and only rewrites the files. Add
`--discard-project` to delete the Brightway project once the files are
written, or `--fresh` to start from an empty project (after an interrupted
import, for instance).

The command ends by printing the next step.

---

## 3. Fetch the flow list and build the registry

One more input is not in git, because it is larger than the repository's
file-size guard: the Brightway Flows consensus elementary flow list
(`source/harmonised-flows-simple.json.gz`, 46 MB, ODbL,
[doi:10.5281/zenodo.23554066](https://doi.org/10.5281/zenodo.23554066)).
It needs no licence, and one copy serves both releases. The command checks
its sha256:

```bash
uv run dds-fetch-harmonised-flows
```

The Agribalyse inventories themselves need no step: they ship in git as
`source/AGB32_ecoinvent_free.CSV.xz` and `source/AGB40_ecoinvent_free.CSV.xz`
and are decompressed into `cache/<version>/` on first use.

Then build the registry and run the pipeline:

```bash
uv run dds-build-registry
uv run dds-build-ef-flows-registry
uv run dds-build-biosphere-catalog
uv run dds-build-method-cfs-registry
uv run dds-build-ecoinvent-catalog
uv run dds-link-all
uv run dds-backtest
```

The guide of each release ([AGRIBALYSE-3.2.md](AGRIBALYSE-3.2.md),
[AGRIBALYSE-4.0.md](AGRIBALYSE-4.0.md)) continues from here.

---

## 4. If you already have ecoinvent in a Brightway project

`dds-bootstrap-ecoinvent` is the supported path. The exchange file and the two
name files can also be written from any Brightway project that holds the
ecoinvent cutoff database, without `bw2data`:

```bash
uv run dds-snapshot-ecoinvent-exchanges \
  --sqlite /path/to/<project>/lci/databases.db \
  --db-name ecoinvent-3.11-cutoff
uv run dds-snapshot-ecoinvent-catalogs --help
```

Brightway keeps one `databases.db` per project. The exchange command stops
with an error when the file holds no exchange of that database, which is what
happens with another project's file. The EF methods file has no stand-alone
command; its shape is the one `EcoinventMetadataSnapshotter`
([`src/bootstrap/ecoinvent.py`](src/bootstrap/ecoinvent.py)) writes.

---

## 5. Never re-commit the regenerated data

It applies to ADEME's full SimaPro exports too, if you hold one:
`source/AGB32_final.CSV` and `source/AGB40_WO_EI.CSV` embed ecoinvent
inventories (the `… - Copied from Ecoinvent U` and `… - Adapted from Ecoinvent U`
processes), and `source/AGB40_W_EI.CSV` holds the whole ecoinvent background.
They are gitignored. The guard refuses every file under `source/` whose name
holds `.csv` in any case, so also a compressed or renamed copy and one in a
subfolder, and a file named `AGB32_final.*`, `AGB40_WO_EI.*` or `AGB40_W_EI.*`
anywhere. The exceptions are the two stripped archives
`source/AGB32_ecoinvent_free.CSV.xz` and `source/AGB40_ecoinvent_free.CSV.xz`,
by their exact paths. The guard opens them and refuses one while a
`Copied from` or `Adapted from Ecoinvent` block is still inside, and
`tests/integration/test_ecoinvent_free_csv_shipped.py` checks the archive of
the selected release (4.0 by default) against its manifest.

This applies equally to everything *derived* from the regenerated data. Once
the pipeline has run, these outputs carry licensed numbers too. Every run
folder holds one release (`<version>` is `3.2` or `4.0`):

| Path | Written by | Licensed content |
|---|---|---|
| `cache/<version>/scoring_packages/<hash>/` | `dds-link-all` | ecoinvent exchange amounts and the registry CFs, as CSR matrices |
| `cache/<version>/importer_cache.pkl`, `cache/<version>/linked_cache.pkl` | `dds-link-all` | the parsed and linked SimaPro CSV: the linked one holds the unit processes rebuilt from the ecoinvent snapshot, with their amounts, and both hold ADEME's copied ecoinvent processes when the full export was read |
| `registry/<version>/method_cfs/<slug>/` | `dds-build-method-cfs-registry` | per-method CFs, including those inherited from the EF methods snapshot |
| `registry/<version>/cf_comparison_join.parquet`, `dashboard/<version>/cf_comparison.csv` | `dds-compare-cfs`, `dds-build-cf-comparison-csv` | the registry CF of each flow (`cf_registry`) |
| `to_review/<version>/cf_comparison/` | `CfComparisonExporter` | the mean registry CF of each flow |
| `dashboard/<version>/decomp/` | `dds-build-flow-decomp` | per-flow inventory and registry CF for each product |
| `dashboard/<version>/product_reasons.json` | `dds-build-product-reasons` | notes written from the decomposition's flow shares and CF differences |
| `registry/<version>/ecoinvent_catalog.parquet`, `registry/<version>/activity_catalog.parquet` | `dds-build-ecoinvent-catalog`, `dds-link-all` | the dataset list with bw2io's `code`, as in the activities snapshot |
| `bw_package/<version>/` | `dds-build-bw-package` | ecoinvent LCI amounts and the registry CFs |

The guard also refuses `registry/<version>/ademe_technosphere_targets.parquet`,
the 4.0 technosphere targets that `dds-build-registry` materialises when they
were derived from the export with ecoinvent background.

The repo keeps these paths out of git in two places:

1. `.gitignore` — the `ecoinvent EULA` block (the snapshot files of every
   ecoinvent version and `registry/*/method_cfs/`), the entries for SimaPro
   exports under `source/` and for ADEME's full exports by name, and the
   entries `registry/*/`, `cache/`, `dashboard/*/*`, `to_review/*` and
   `bw_package/`.
2. A pre-commit guard at `.githooks/pre-commit`, which refuses the licensed
   files, the activities and elementary-flow snapshots, every path in the
   table above (in a release folder or not), any SimaPro export under
   `source/` but the stripped archives, a stripped archive while an embedded
   ecoinvent block is still inside, and ADEME's full exports by name
   anywhere, wired into the existing `pre-commit`
   framework as the `ecoinvent-eula-guard` hook. Activate once per clone (this
   also installs the ruff hooks):

   ```bash
   pip install pre-commit   # if not already present
   pre-commit install
   ```

   If you don't use the `pre-commit` framework, run the guard as a raw git hook
   instead: `git config core.hooksPath .githooks`. Don't do both:
   `core.hooksPath` overrides `.git/hooks`, so `pre-commit install` would be
   bypassed.

The guard also refuses a `bw_package` directory anywhere in a path, an archive
of it (`bw_package.zip`, `bw_package.tar.gz` and the like), and the matrix files of a scoring package or a Brightway
export under any directory name (`*.csr.npz`; `technosphere.*.npy`,
`biosphere.*.npy`, `characterization.*.npy`), so an export written with
`--out` is caught as well. Both hold under `src/` and `tests/` too, so a test
fixture cannot be a matrix file of these names. It refuses suffixed copies of the licensed files
(`…-exchanges.parquet.bak`) on purpose: they hold the same data. It checks
renamed and non-ASCII paths. It allows the tracked elementary-flow list
`source/biosphere3-flows.json`,
`registry/<version>/method_cfs/_index.json`,
`registry/<version>/cf_comparison_by_code.parquet` (SimaPro CFs only) and the
product scores under `dashboard/<version>/backtest/`.

If `git add -f` stages any of these paths, the guard aborts the commit. Do not
override it.

The hook protects only a clone where it is activated. CI runs the same script
over what a pull request adds or changes (`ci.yml`, job `guard`:
`.githooks/pre-commit --range HEAD^1 HEAD` on the merge commit), so a
contribution from a fork that never activated it is refused there.

---

## 6. Maintainer side: producing the shipped files

Only for maintainers who hold ADEME's full export. Everyone else can stop here.

### Agribalyse 3.2

With `source/AGB32_final.CSV` present:

```bash
uv run dds-strip-ecoinvent --agribalyse-version 3.2
uv run dds-derive-adaptations --agribalyse-version 3.2
```

[AGRIBALYSE-3.2.md](AGRIBALYSE-3.2.md) describes the files these write.

### Agribalyse 4.0 (maintainer side)

Needs ADEME's full export without ecoinvent background at
`source/AGB40_WO_EI.CSV` (never committed; the guard refuses it, see
section 5). With that file present the pipeline reads it instead of
the shipped archive.

```bash
uv run dds-strip-ecoinvent        # the archive, its manifest, the names of the stripped extracts
uv run dds-derive-adaptations     # the recipes of the adapted datasets
uv run --extra test pytest tests/integration/test_ecoinvent_free_csv_shipped.py tests/integration/test_adapted_recipes_shipped.py
```

`dds-strip-ecoinvent` removes a block when its product line carries
`Copied from Ecoinvent` or `Adapted from Ecoinvent` (in the name or in the
library category), when its identifier is on the deletion list or in
`source/agribalyse-<version>-strip-additional-processes.json`, or when its comment
starts with `Original name from ecoinvent`. It refuses to write an archive in
which such a block is left.

`dds-derive-adaptations` reads two curated files:
`source/agribalyse-4.0-adapted-aggregated-datasets.json` (ADEME's stated
adaptation of each aggregated dataset, in terms of the inputs of the ecoinvent
activity it starts from) and `source/agribalyse-4.0-adapted-mixes.json`
(datasets that are ADEME's mix of other adapted datasets).

After a new export: `uv run dds-reset`, `uv run dds-link-all`, then
`uv run python scripts/derive_40_deletions.py` (the deletion artifacts are
keyed by SimaPro process identifier), `uv run dds-build-registry`, the two
commands above, and a second `dds-link-all`; check `unlinked/4.0/` before
`dds-backtest`. `scripts/derive_40_ademe_targets.py` regenerates
`source/randonneur_packages/agribalyse-4.0-ademe-technosphere-targets.json`
(SimaPro name to ecoinvent activity name, reference product and location; names
only) and needs the export with ecoinvent background, which only ADEME and
EVEA hold. The entries marked `forced` are 49 datasets that the AGRIBALYSE
library holds under another geography's name (`Biowaste {RoW}` holds the {IN}
market); ADEME's published results use that content, so the names are linked
to the dataset the library holds.

The other derived 4.0 artifacts (committed, regenerate after a snapshot
refresh) come from `scripts/derive_40_flowmap.py`, `scripts/derive_40_curated.py`,
`scripts/derive_40_deletions.py` and `scripts/review_40_residuals.py`. All
ratchet: rerunning never drops previously derived entries.
