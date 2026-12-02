# sentier-agribalyse-4.0

```mermaid
flowchart LR
    agb["AGRIBALYSE 4.0 SimaPro CSV without ecoinvent content (ADEME/EVEA, in the repo)"] -- read --> repo["sentier-agribalyse-4.0"]
    ei["ecoinvent 3.11 cutoff (your licence)"] -- "bootstrap, snapshot" --> repo
    bf["Brightway Flows 1.1.0 (Zenodo)"] -- fetch --> repo
    ef["EF v3.1 CFs (JRC parquet)"] -- read --> repo
    rd["randonneur_data"] -- read --> repo
    repo -- write --> bw["Brightway package (bw_package/, local)"]
    repo -- write --> dash["dashboard (local)"]
```

## What it is

Sentier-native adapter for **AGRIBALYSE 4.0** (ADEME, SimaPro export prepared by EVEA).
It imports the inventories, links them against **your ecoinvent 3.11 cutoff** through a tiered `MappingRegistry`, and scores every product with the EF v3.1 methods.
A clone and an ecoinvent 3.11 licence are enough: no file has to be requested from ADEME.
The runtime is bw2data-free: it reads `source/` and `registry/` only.

The static dashboard has two data views, **Emissions** (absolute EF v3.1 scores per kg product) and **Δ vs EVEA 4.0** (our scores against EVEA's official 4.0 results), plus a **Distributions** tab.
Derived from [sentier-agribalyse](https://github.com/sentier-dev/sentier-agribalyse), the 3.2 adapter.

## What is in the repository, and what is rebuilt on your machine

- `source/AGB40_ecoinvent_free.CSV.xz` holds the AGRIBALYSE 4.0 inventories (19,118 process blocks). Every block that is a copy of an ecoinvent dataset, or ADEME's adaptation of one, has been removed from it (3,054 blocks).
- The copies are linked to the datasets of your own ecoinvent 3.11.
- ADEME's adapted datasets are rebuilt at link time from your ecoinvent and `source/agribalyse-4.0-adapted-processes.json`, which holds ADEME's changes only (what was removed, drawn from another provider, or added) and no ecoinvent amount.
- No ecoinvent amount and no ecoinvent dataset documentation is in the repository. `.gitignore` and the `.githooks/pre-commit` guard keep it that way. Never force past the guard.

See [BOOTSTRAP.md §7](BOOTSTRAP.md#7-agb-40-specifics) for the details and for the maintainer-side tools.

### How close the results are

Measured on 2,436 products against the AGRIBALYSE 4.0 results computed by EVEA in SimaPro (release 0.3.0, ecoinvent 3.11 cutoff):

| Indicator | Products within 1 % | within 5 % |
|---|---|---|
| Climate change | 92.7 % | 97.2 % |
| Climate change, fossil | 92.5 % | 97.0 % |
| Climate change, land use and land use change | 95.6 % | 97.0 % |
| Climate change, biogenic | 87.9 % | 94.9 % |
| Ionising radiation | 94.3 % | 97.8 % |
| Particulate matter | 91.9 % | 97.5 % |
| Photochemical ozone formation | 94.3 % | 97.6 % |
| Eutrophication, marine | 95.0 % | 97.5 % |
| Eutrophication, freshwater | 88.3 % | 96.4 % |
| Energy resources | 89.8 % | 97.7 % |

Water use, the toxicity indicators, ozone depletion, acidification and mineral resources differ more: the characterisation factors here are the EF v3.1 ones as implemented for ecoinvent, not SimaPro's adapted table, and water use is built differently.

Known gaps of this release:

- Nine adapted datasets are not rebuilt (`not_rebuilt` in `source/agribalyse-4.0-adapted-processes.json`): three background datasets of the maple syrup inventories, polylactide granulate and scrap steel to inert landfill (ecoinvent 3.11 no longer has their source), the French dairy wastewater treatment, a trellis system, a mustard proxy and small-fish canning. Their consumers are listed in `unlinked/technosphere_unlinked.json` after a run (about 70 inputs out of 180,000).
- Canned mussels and canned salmon are about 25 to 30 % above the reference on climate change; coconut and persimmon about 5 to 7 % below. Not explained yet.
- Datasets held by ADEME as aggregated inventories are rebuilt as unit processes in your ecoinvent, from ADEME's description of what was changed.

```mermaid
flowchart LR
    reg[dds-build-registry] --> ef[dds-build-ef-flows-registry] --> bio[dds-build-biosphere-catalog] --> cfs[dds-build-method-cfs-registry] --> link[dds-link-all]
    eic[dds-build-ecoinvent-catalog] --> link
    link --> bt[dds-backtest] --> views[dds-build-score-views] --> decomp[dds-build-flow-decomp] --> reasons[dds-build-product-reasons]
```

## Prerequisites

- Python 3.11+ and [uv](https://docs.astral.sh/uv/).
- An ecoinvent licence covering version 3.11, with `ECOINVENT_USERNAME` / `ECOINVENT_PASSWORD` in `.env`. The ecoinvent-derived `source/` files are generated once per [BOOTSTRAP.md](BOOTSTRAP.md) and stay on your machine.
- The `pardiso` extra. Every scoring CLI defaults to `--solver pardiso` and falls back to scipy with a warning when pypardiso is missing; scipy's SuperLU takes close to an hour per factorisation of the full matrix (pardiso: seconds) and rejects some matrix variants as "exactly singular", so install it.
- Optional: the `claude` binary, or `ANTHROPIC_API_KEY` with `--use-api`, for the two LLM commands.

## Install

```bash
uv sync --extra test --extra pardiso
```

Add `--extra bw` for the Brightway export (`bw_processing`, `bw2calc`).

Activate the EULA guard once per clone (or `pre-commit install`, not both):

```bash
git config core.hooksPath .githooks
```

The bootstrap toolchain (`bw2io`, `bw2data`, `ecoinvent_interface`) is a separate extra: `uv sync --extra bootstrap`.

Tests: `uv run --extra test pytest` (slow tests are opt-in with `-m slow`).

## Use

Every entry point runs as `uv run <command>` (or `uv run python -m cli.<module>`).

| Command | What it does |
|---|---|
| `dds-snapshot-ecoinvent-catalogs` | Dump ecoinvent activity and biosphere nomenclature JSONs from the bootstrap Brightway SQLite. Licensed, one-time. |
| `dds-snapshot-ecoinvent-exchanges` | Dump ecoinvent exchanges to `source/ecoinvent-3.11-cutoff-exchanges.parquet` from the same SQLite. Licensed, one-time. |
| `dds-fetch-harmonised-flows` | Download the Brightway Flows 1.1.0 list from Zenodo into `source/` and check its sha256. One-time. |
| `dds-build-registry` | Build the mapping `registry/*.parquet` from every `source/` artifact. Foundation for everything else. |
| `dds-build-ef-flows-registry` | Emit `registry/ef_flows.parquet` from the registry target index and the EF methods snapshot. |
| `dds-build-biosphere-catalog` | Emit `registry/biosphere_catalog.parquet` from the biosphere snapshots and `ef_flows.parquet`. |
| `dds-build-ecoinvent-catalog` | Emit `registry/ecoinvent_catalog.parquet` from the activities snapshot. |
| `dds-build-method-cfs-registry` | Emit the per-method CF parquets under `registry/method_cfs/`. `dds-link-all` rebuilds them too. |
| `dds-link-all` | Import the CSV, apply transforms, match biosphere and technosphere, write the scoring package and `dashboard/run_report.json`. |
| `dds-run-end-to-end` | Link, then score a small product sample. Quick smoke. |
| `dds-backtest` | Score every mapped product against the ADEME 3.2 reference. Writes `dashboard/backtest/*.parquet` and `dashboard/backtest_pass1.csv`. |
| `dds-build-score-views` | Write `dashboard/emissions.csv`, `dashboard/cross_version.csv`, and `dashboard/vs_evea.csv` (the last only when the EVEA xlsx is present). |
| `dds-build-flow-decomp` | Write per-product flow-decomposition JSONs to `dashboard/decomp/` for the drill-down panel. |
| `dds-build-product-reasons` | LLM outlier notes into `dashboard/product_reasons.json` for cell tooltips. Optional. |
| `dds-audit-evea-collisions` | Needs the export with ecoinvent background, which only ADEME and EVEA hold: list entries of EVEA's SimaPro library whose name and ecoinvent identity disagree (`source/AGB40_W_EI.CSV`), measure each on every product, write `to_review/evea_name_collisions.csv` and measured notes into `dashboard/product_reasons.json`. |
| `dds-decompose-score` | Explain one `(product, method)` score by its top biosphere flows. |
| `dds-compare-cfs` | SimaPro-vs-registry CF comparison. Writes `registry/cf_comparison_*.parquet` and `dashboard/cf_comparison.csv`. Seed `cache/simapro-EF31-adapted-cfs.parquet` from `source/` first. |
| `dds-build-cf-comparison-csv` | Re-flatten `registry/cf_comparison_join.parquet` into `dashboard/cf_comparison.csv` without recomputing. |
| `dds-build-packages` | Author randonneur datapackages into `source/randonneur_packages/` plus the residuals review xlsx. |
| `dds-mappings-comparison` | Regenerate `to_review/mappings_comparison.xlsx` from `cache/importer_cache.pkl`. |
| `dds-llm-suggest-mappings` | Ask an LLM to resolve residual unlinked biosphere flows. Accepted picks are appended to `source/agribalyse-4.0-biosphere-residuals-llm-reviewed.xlsx`. |
| `dds-strip-ecoinvent` | Maintainer side: write `source/AGB40_ecoinvent_free.CSV.xz` and its manifest from ADEME's full export. |
| `dds-derive-adaptations` | Maintainer side: write the recipes of ADEME's adapted datasets, without ecoinvent amounts. |
| `dds-reset` | Delete `cache/scoring_packages/`, the CSV parse cache, the linked cache and `source/agribalyse-<version>-parameter-overrides.csv` so the next link re-parses the CSV. `--keep-overrides`. |
| `dds-build-skeleton` | Extract an AGB-only skeleton (ecoinvent columns zeroed) from a cached scoring package. |
| `dds-build-bw-package` | Export `bw_package/`: bw_processing datapackages plus a standalone importer for Brightway / Activity Browser. Needs the `bw` extra. See [Use AGRIBALYSE 4.0 in Activity Browser](#use-agribalyse-40-in-activity-browser). |
| `dds-set-parameter` | Override one SimaPro input parameter (`--product <code>` or `--all-products`), then relink and backtest. `--fast`, `--no-rescore`. See [Changing parameters](#changing-parameters-no-simapro-required). |
| `dds-list-parameters` | Names, definition counts, value ranges and active overrides. `--name-like`, `--product`. |
| `dds-clear-parameters` | Remove overrides (all, `--name`, `--product`). |
| `dds-build-parameters` | Materialize `registry/parameters.parquet` and `registry/exchange_formulas.parquet` from the parse cache. |

Useful flags:

- `dds-link-all --no-llm` disables the LLM and curated-synonym tiers.
- `dds-backtest --solver pardiso --workers 6` is the usual full run.
- `dds-run-end-to-end --skip-linking` reuses the last link.
- `dds-decompose-score --database agribalyse-4.0 --code <code> --method climate --top-n 15`; add `--inventory` for uncharacterised flows.

## Changing parameters (no SimaPro required)

AGB 4.0's SimaPro process-level parameters (904 names across 15,092 processes, packaging and retail transport included) are editable from the command line. Only input parameters accept overrides; calculated parameters are formula-derived and refuse with their formula.

```bash
uv run dds-list-parameters --name-like packaging                       # names, counts, value ranges, active overrides
uv run dds-set-parameter Packaging_Weight 0.03 --product AGRIBALU000000003110412   # one process (here: stuffed green olives, at supermarket)
uv run dds-set-parameter Packaging_Weight 0.03 --all-products          # every process that defines it
uv run dds-clear-parameters                                            # back to the baseline
```

`dds-set-parameter` writes the override to `source/agribalyse-<version>-parameter-overrides.csv` (gitignored; a process-specific row beats a `*` row), prints the changed exchange amounts, then reruns `dds-link-all` and `dds-backtest` so the dashboard shows the scenario. `--no-rescore` skips the rerun. `--fast` replays only the scoring-package stage against the cached linked graph (`cache/linked_cache.pkl`) and ratio-patches the amounts; exchanges whose baseline evaluates to 0 are reported and need the full path. Baseline and what-if scoring packages coexist in `cache/scoring_packages/` because the content hash covers the amounts. `dds-reset` deletes the overrides file unless you pass `--keep-overrides`. Process codes are the SimaPro identifiers (`AGRIBALU…` since the 2026-10-20 export; the earlier `TraiEVEA…` / `EI3…` codes were renumbered by EVEA), listed in `registry/activity_catalog.parquet`; pick a process that sits in the chain of a scored product (the `at supermarket` / `at distribution` stages of a CIQUAL product do, many test chains do not), otherwise the override is applied but no dashboard score moves.

Rebuilds are deterministic: after `dds-clear-parameters` the next run reproduces the original scores exactly.

### Changing parameters in SimaPro instead

For structural edits (new parameters, changed formulas), edit in SimaPro, re-export with the original settings, place the export at `source/AGB40_WO_EI.CSV` (it then takes precedence over the shipped archive), then run `uv run dds-reset`, `uv run dds-link-all`, `uv run dds-backtest`. `dds-reset` is required because the CSV parse cache does not hash the source file. A new ADEME/EVEA export additionally needs the identifier-keyed deletion artifacts re-derived (`scripts/derive_40_deletions.py` after the first link, then `dds-build-registry` and a second link), see BOOTSTRAP.md §7.

## Typical workflow

1. One-time: generate the ecoinvent snapshots per [BOOTSTRAP.md](BOOTSTRAP.md), then `uv run dds-fetch-harmonised-flows`.
2. `uv run dds-build-registry`
3. `uv run dds-build-ef-flows-registry`, then `dds-build-biosphere-catalog`, `dds-build-ecoinvent-catalog`, `dds-build-method-cfs-registry`.
4. `uv run dds-link-all`
5. `uv run dds-backtest --solver pardiso --workers 6`
   - What-if: `uv run dds-set-parameter <name> <value> --all-products --fast`, see [Changing parameters](#changing-parameters-no-simapro-required).
6. `uv run dds-build-score-views`
7. `uv run dds-build-flow-decomp --solver pardiso`
8. Optional: `uv run dds-build-product-reasons` (LLM notes for cell tooltips).
9. Optional: `uv run dds-build-bw-package` for Activity Browser users, see [Use AGRIBALYSE 4.0 in Activity Browser](#use-agribalyse-40-in-activity-browser). `bw_package/` embeds ecoinvent data; it is gitignored and blocked by the guard.
10. Serve the dashboard:

```bash
uv run python -m http.server 8000 --directory dashboard
```

Then open `http://localhost:8000/backtest_dashboard.html`.
The UI shell and the vendored JS ship in git; the generated data files are gitignored and are rebuilt by steps 5 to 8.
A missing data file leaves its view empty.

## Use AGRIBALYSE 4.0 in Activity Browser

This is the route for an Activity Browser (AB) or plain Brightway user who wants the linked AGB 4.0 x ecoinvent 3.11 system as a normal bw2data project, without touching this repo's Python stack afterwards. It takes about 30 minutes end to end and needs your own ecoinvent 3.11 licence (nothing licensed ships in this repo, so there is no download link).

**What you get:** one bw2data project, `agribalyse-4.0-ef31`, holding the activities database (all AGB 4.0 processes plus the ecoinvent 3.11 background they use), its biosphere, and the EF v3.1 methods including the AWARE water corrections. Scores in AB equal this pipeline's scores: the export refuses to write unless stock `bw2calc` reproduces them, and the importer re-checks a sample in your own environment.

### 1. Build the linked system once (this repo, its own environment)

Follow [Prerequisites](#prerequisites) and [Install](#install), then:

```bash
uv sync --extra test --extra pardiso --extra bw
# One-time, licensed: regenerate the ecoinvent 3.11 snapshots, see BOOTSTRAP.md
uv run dds-build-registry
uv run dds-build-ef-flows-registry
uv run dds-build-biosphere-catalog
uv run dds-build-ecoinvent-catalog
uv run dds-build-method-cfs-registry
uv run dds-link-all
uv run dds-build-bw-package        # writes bw_package/ and parity-checks it
```

`dds-build-bw-package` ends with `parity check: PASS`. The `bw_package/` folder (about 40 MB) is the whole deliverable for the next step; it contains:

- `inventory/` and `methods/<slug>/`: `bw_processing` datapackages, scorable directly with `bw2calc` 2.x (`cd bw_package && python run_example.py`), no project needed.
- `import_into_brightway.py`: the standalone importer for step 2. It imports nothing from this repo.
- `metadata/`: the activity, product and biosphere tables, the method list, `parity_samples.json` with expected scores, and `manifest.json` with the versions and the parity result.
- `README.md`: usage of the export on its own.

### 2. Import it from your Activity Browser environment

Run the importer with the Python that has AB or Brightway installed. It writes into your Brightway data directory with your `bw2data`, so nothing here is pinned; both generations work (legacy `bw2data` 3.x as in `activity-browser` 2.11, and `bw2data` 4.x / bw2.5).

```bash
conda activate <your-activity-browser-env>
conda install pyarrow                    # once; AB environments ship pandas without a parquet engine
cd bw_package
python import_into_brightway.py --verify 3
```

The script creates the project, writes the biosphere and activities databases, registers the methods, then re-scores 3 products against `metadata/parity_samples.json` and prints `Parity OK`. Expect about 3 minutes on bw2data 4 and 15 to 20 minutes on bw2data 3 (no pardiso there). Then open Activity Browser, select the `agribalyse-4.0-ef31` project, and use the `agribalyse-4.0-ef31` database and the `EF v3.1` methods like any other.

Flags, all optional:

| Flag | Default | Meaning |
|---|---|---|
| `--project NAME` | `agribalyse-4.0-ef31` or `$BW_PROJECT` | Target bw2data project. |
| `--brightway-dir PATH` | `$BRIGHTWAY2_DIR` or bw2data's default | Where the project is stored. |
| `--verify N` / `--no-verify` | `--verify 3` | Re-score N products against the shipped expected scores. |
| `--overwrite` | off | Replace the databases if the project already has them. |
| `--bundle-dir PATH` | the script's own folder | Location of `inventory/`, `methods/`, `metadata/`. |

A `.env` file next to the script with `BW_PROJECT` or `BRIGHTWAY2_DIR` is read too; flags win over it.

### If something goes wrong

- `no parquet engine is installed`: run `conda install pyarrow` (or `pip install pyarrow`) in the same environment as AB, then retry.
- `bw2io X cannot run next to bw2data Y`: your environment has bw2data 4 with an old bw2io. Run the printed `pip install -U "bw2io>=0.9.3"` and retry. The importer checks this before opening the project, so nothing is half-written.
- `project already has database(s)`: add `--overwrite`, or choose another `--project`.
- Parity fails: the export and the environment disagree. Rebuild `bw_package/` after `dds-link-all` and import again; do not hand-edit the export.
- Slow `--verify`: install `pypardiso` in the AB environment, or pass `--no-verify` once you have seen it pass.

> **EULA:** `bw_package/` contains ecoinvent LCI amounts composed from your locally regenerated `source/` data. It is gitignored and blocked by the pre-commit guard. Never commit, upload or hand it to someone without their own ecoinvent licence; they regenerate it with their own credentials from step 1.

## Layout

```
source/      inputs and the randonneur packages we publish (licensed files gitignored)
cache/       parquet caches, importer pickle, scoring packages (gitignored)
registry/    built MappingRegistry parquets, the single mapping truth (gitignored)
dashboard/   static React UI shell in git; run reports, audit logs, and view data gitignored
to_review/   human-review artifacts
unlinked/    residual unlinked exports
bw_package/  Brightway export (gitignored, EULA-guarded)
scripts/     ecoinvent 3.11 bootstrap and 4.0 artifact derivation scripts
src/         the package, flat layout (cli/, registry/, matching/, scoring/, reporting/, bw_export/, bw_import/, ...)
tests/       pytest suite (unit + integration; slow tests opt-in with -m slow)
BOOTSTRAP.md how a licensed user regenerates the gitignored ecoinvent-derived files
```

## Licence

Code is MIT, as declared in `pyproject.toml`. No ecoinvent data ships in this repo; see [BOOTSTRAP.md](BOOTSTRAP.md).
