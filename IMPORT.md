# AGRIBALYSE adapter: import and application reference

```mermaid
flowchart LR
    agb["Agribalyse 3.2 and 4.0 SimaPro exports without ecoinvent content (ADEME, in the repo)"] -- read --> repo["sentier-agribalyse"]
    ei["ecoinvent 3.9.1 or 3.11 cutoff (your licence)"] -- "dds-bootstrap-ecoinvent" --> repo
    bf["Brightway Flows 1.1.0 (Zenodo)"] -- "dds-fetch-harmonised-flows" --> repo
    ef["EF v3.1 CFs (JRC parquet)"] -- read --> repo
    rd["randonneur_data"] -- read --> repo
    repo -- write --> dash["dashboard/ (local)"]
    repo -- write --> bw["bw_package/ (Brightway, Activity Browser, local)"]
```

## What it is

Public, ecoinvent-EULA-clean adapter that brings ADEME's Agribalyse into Brightway 2.5.
It imports the Agribalyse inventories, links them to your own ecoinvent through a tiered `MappingRegistry`, scores every product with the EF v3.1 methods, compares the scores with the reference in a static dashboard, and exports the linked system for Brightway and Activity Browser.

One codebase runs two releases. **ADEME recommends AGRIBALYSE 4.0** and no longer recommends 3.2 for new work; 3.2 stays buildable to reproduce earlier results.

| | Agribalyse 3.2 | Agribalyse 4.0 |
|---|---|---|
| Guide | [AGRIBALYSE-3.2.md](AGRIBALYSE-3.2.md) | [AGRIBALYSE-4.0.md](AGRIBALYSE-4.0.md) |
| ecoinvent you need | 3.9.1 cutoff | 3.11 cutoff |
| Inventories in git | `source/AGB32_ecoinvent_free.CSV.xz` | `source/AGB40_ecoinvent_free.CSV.xz` |
| Scores compared with | ADEME's published 3.2 scores | ADEME's published 4.0 scores (and EVEA's SimaPro results) |
| Run folders | `registry/3.2/`, `dashboard/3.2/`, ... | `registry/4.0/`, `dashboard/4.0/`, ... |

Each guide says what ships for that release, how close the scores are, and the steps to run it.
A clone plus the matching ecoinvent licence is enough for either: no file has to be requested from ADEME.

No ecoinvent data ships in git. The Agribalyse archives have every copied or adapted ecoinvent dataset removed; the pipeline rebuilds them at link time from your own ecoinvent. The ecoinvent-derived files it writes under `source/` and `registry/` are gitignored, and the pre-commit guard refuses those holding amounts, CFs or the dataset list. See [BOOTSTRAP.md](BOOTSTRAP.md).

## Choosing the release

Every command takes `--agribalyse-version 3.2` or `--agribalyse-version 4.0`.
Without the flag, the environment variable `DDS_AGRIBALYSE_VERSION` decides (it can sit in `.env`), and without it the latest release, 4.0.

```bash
uv run dds-link-all --agribalyse-version 4.0
# or once per shell
export DDS_AGRIBALYSE_VERSION=4.0
uv run dds-link-all
```

To recreate the previous 3.2 release, pass `3.2` instead.

The two releases never share a run folder, so one clone holds the registry, caches, dashboard data and Brightway export of both. `source/` is shared; files that belong to one release carry the version in their name (`agribalyse-4.0-*.json`, `ecoinvent-3.11-*`).

## Prerequisites

- Python 3.11+ and [uv](https://docs.astral.sh/uv/).
- Network access once, for `dds-fetch-harmonised-flows` (46 MB from Zenodo).
- An ecoinvent licence covering the version of your release. Credentials go in `.env` as `ECOINVENT_USERNAME` and `ECOINVENT_PASSWORD`; `dds-bootstrap-ecoinvent` does the rest once per clone and per release: see [BOOTSTRAP.md](BOOTSTRAP.md).
- The `pardiso` extra, for speed. Every scoring command defaults to `--solver pardiso` and falls back to scipy with a warning when pypardiso is missing. scipy gives the same scores and takes minutes per factorisation of the full matrix (pardiso: seconds).
- Apple Silicon: pypardiso needs Intel's `mkl`, published for Linux and Windows on x86_64 only. The `pardiso` extra installs nothing on other machines, so the commands below work unchanged and scoring runs on scipy.
- Optional: the `claude` binary, or `ANTHROPIC_API_KEY` with `--use-api`, for the two LLM commands.

## Install

```bash
uv sync --extra pardiso
```

Add `--extra bootstrap` to snapshot ecoinvent, `--extra bw` for the Brightway export, `--extra test` for pytest, `--extra llm-api` for `--use-api`. pip works too: `pip install -e ".[pardiso]"`.

Activate the EULA guard once per clone (or `pre-commit install`, not both):

```bash
git config core.hooksPath .githooks
```

Tests: `uv run --extra test --extra pardiso --extra bw pytest` (slow tests are opt-in with `-m slow`).

## Commands

Run every command as `uv run <command>`. The steps in order are in the guide of each release.

```mermaid
flowchart LR
    boot["dds-bootstrap-ecoinvent (once)"] -.-> reg[dds-build-registry]
    fetch["dds-fetch-harmonised-flows (once)"] -.-> reg
    reg --> ef[dds-build-ef-flows-registry] --> bio[dds-build-biosphere-catalog] --> cfs[dds-build-method-cfs-registry] --> link[dds-link-all]
    eic[dds-build-ecoinvent-catalog] --> link
    link --> bt[dds-backtest] --> decomp[dds-build-flow-decomp] --> reasons[dds-build-product-reasons]
    bt --> views["dds-build-score-views (4.0)"]
    cfs --> cmp["dds-compare-cfs (3.2 dashboard tab)"]
    link --> bwp[dds-build-bw-package]
```

| Command | What it does |
|---|---|
| `dds-bootstrap-ecoinvent` | Once per clone and per version. Download ecoinvent with your credentials and write the four ecoinvent-derived files under `source/`. Needs the `bootstrap` extra. `--fresh`, `--discard-project`. |
| `dds-snapshot-ecoinvent-exchanges` | Alternative for an existing Brightway project: dump its ecoinvent exchanges into `source/`. |
| `dds-snapshot-ecoinvent-catalogs` | Same alternative, for the activity and elementary-flow names. |
| `dds-fetch-harmonised-flows` | Download the Brightway Flows 1.1.0 list from Zenodo into `source/` and check its sha256. One-time. |
| `dds-build-registry` | Build the mapping `registry/<version>/*.parquet` from every `source/` artifact. Foundation for everything else. |
| `dds-build-ef-flows-registry` | Emit `registry/<version>/ef_flows.parquet` from the registry target index and the EF methods snapshot. |
| `dds-build-biosphere-catalog` | Emit `registry/<version>/biosphere_catalog.parquet` from the biosphere snapshots and `ef_flows.parquet`. |
| `dds-build-ecoinvent-catalog` | Emit `registry/<version>/ecoinvent_catalog.parquet` from the activities snapshot. |
| `dds-build-method-cfs-registry` | Emit the per-method CF parquets under `registry/<version>/method_cfs/`. `dds-link-all` rebuilds them too. |
| `dds-link-all` | Import the CSV, apply transforms, match biosphere and technosphere, write the scoring package and `dashboard/<version>/run_report.json`, and the characterization audit receipt `dashboard/<version>/characterization_audit.json`. Only a passing audit emits a package. If the headline climate method is missing or no emitted core gas is recognised, the audit receipt records the reason and `run_report.json` keeps pointing at the last package. |
| `dds-run-end-to-end` | Link, then score a small product sample. Quick smoke. |
| `dds-backtest` | Score every mapped product and compare with ADEME's published reference scores of the selected release (3.2 or 4.0). Writes `dashboard/<version>/backtest/*.parquet` and `dashboard/<version>/backtest_pass1.csv`. |
| `dds-build-score-views` | 4.0 only. Write `dashboard/<version>/emissions.csv`, `dashboard/<version>/cross_version.csv`, and `dashboard/<version>/vs_evea.csv` (against EVEA's results sheet, `source/Impacts AGB40 final.xlsx`). |
| `dds-build-flow-decomp` | Write per-product flow-decomposition JSONs to `dashboard/<version>/decomp/` for the drill-down panel. |
| `dds-build-product-reasons` | LLM outlier notes into `dashboard/<version>/product_reasons.json` for cell tooltips. Optional. |
| `dds-audit-evea-collisions` | 4.0 only. Needs the export with ecoinvent background, which only ADEME and EVEA hold: list entries of EVEA's SimaPro library whose name and ecoinvent identity disagree (`source/AGB40_W_EI.CSV`), measure each on every product, write `to_review/<version>/evea_name_collisions.csv` and measured notes into `dashboard/<version>/product_reasons.json`. |
| `dds-compare-bafu-background` | 4.0 only. Score AGRIBALYSE on the BAFU-2026 background instead of ecoinvent, through ADEME's AGB x BAFU mapping workbooks, and compare the two with the same EF 3.1 factors. Needs `dds-build-bw-package` first and the extras `bw`, `pardiso`, `bafu`. See [AGRIBALYSE-4.0.md](AGRIBALYSE-4.0.md#bafu-as-background-database). |
| `dds-decompose-score` | Explain one `(product, method)` score by its top biosphere flows. |
| `dds-compare-cfs` | SimaPro-vs-registry CF comparison. Writes `registry/<version>/cf_comparison_*.parquet` and `dashboard/<version>/cf_comparison.csv`. Seed `cache/<version>/simapro-EF31-adapted-cfs.parquet` from `source/` first. |
| `dds-build-cf-comparison-csv` | Re-flatten `registry/<version>/cf_comparison_join.parquet` into `dashboard/<version>/cf_comparison.csv` without recomputing. |
| `dds-build-packages` | Author randonneur datapackages into `source/randonneur_packages/` plus the residuals review xlsx. |
| `dds-mappings-comparison` | Regenerate `to_review/<version>/mappings_comparison.xlsx` from `cache/<version>/importer_cache.pkl`. |
| `dds-llm-suggest-mappings` | Ask an LLM to resolve residual unlinked biosphere flows. Accepted picks are appended to `source/agribalyse-<version>-biosphere-residuals-llm-reviewed.xlsx`. |
| `dds-strip-ecoinvent` | Maintainer side: write the ecoinvent-free archive under `source/` and its manifest from ADEME's full export. |
| `dds-derive-adaptations` | Maintainer side: write the recipes of ADEME's adapted datasets, without ecoinvent amounts. |
| `dds-reset` | Delete `cache/<version>/scoring_packages/`, the CSV parse cache, the linked cache with the record of its `--csv`, and `source/agribalyse-<version>-parameter-overrides.csv` so the next link re-parses the CSV. `--keep-overrides`. |
| `dds-build-skeleton` | Extract an AGB-only skeleton (ecoinvent columns zeroed) from a cached scoring package. |
| `dds-build-bw-package` | Export `bw_package/<version>/`: bw_processing datapackages plus a standalone importer for Brightway / Activity Browser. Needs the `bw` extra. See [Activity Browser](AGRIBALYSE-4.0.md#use-agribalyse-40-in-activity-browser). |
| `dds-set-parameter` | Override one SimaPro input parameter (`--product <code>` or `--all-products`), then relink and backtest. `--fast`, `--no-rescore`. See [Changing parameters](#changing-parameters-no-simapro-required). |
| `dds-list-parameters` | Names, definition counts, value ranges and active overrides. `--name-like`, `--product`. |
| `dds-clear-parameters` | Remove overrides (all, `--name`, `--product`). |
| `dds-build-parameters` | Materialize `registry/<version>/parameters.parquet` and `registry/<version>/exchange_formulas.parquet` from the parse cache. |

Useful flags:

- `dds-link-all --no-llm` disables the LLM and curated-synonym tiers.
- `dds-link-all --csv ecoinvent-free` reads the shipped archive although ADEME's full export is in `source/`; `--csv full` requires the full export; `--csv auto` (the default) takes the full export when it is there. `dds-run-end-to-end` takes the same `--csv`. Commands without it follow the last link's choice of the same release.
- `dds-backtest --workers 6` is the usual full run.
- `dds-run-end-to-end --skip-linking` reuses the last link.
- `dds-decompose-score --database agribalyse-4.0 --code <code> --method climate --top-n 15`; add `--inventory` for uncharacterised flows.

## Changing parameters (no SimaPro required)

The SimaPro process-level parameters of both releases are editable from the command line. Only input parameters accept overrides; calculated parameters are formula-derived and refuse with their formula.

```bash
uv run dds-list-parameters --name-like packaging               # names, counts, value ranges, active overrides
uv run dds-set-parameter Packaging_Weight 0.03 --product <code>   # one process
uv run dds-set-parameter Packaging_Weight 0.03 --all-products  # every process that defines it
uv run dds-clear-parameters                                    # back to the baseline
```

`dds-set-parameter` writes the override to `source/agribalyse-<version>-parameter-overrides.csv` (gitignored; a process-specific row beats a `*` row), prints the changed exchange amounts, then reruns `dds-link-all` and `dds-backtest` so the dashboard shows the scenario. `--no-rescore` skips the rerun. `--fast` replays only the scoring-package stage against the cached linked graph and ratio-patches the amounts; exchanges whose baseline evaluates to 0 are reported and need the full path. Baseline and what-if scoring packages coexist in `cache/<version>/scoring_packages/` because the content hash covers the amounts. `dds-reset` deletes the overrides file unless you pass `--keep-overrides`. Process codes are listed in `registry/<version>/activity_catalog.parquet`; pick a process that sits in the chain of a scored product, otherwise the override is applied but no dashboard score moves.

Rebuilds are deterministic: after `dds-clear-parameters` the next run reproduces the original scores exactly.

## Dashboard

```bash
uv run python -m http.server 8000 --directory dashboard
```

Then open `http://localhost:8000/3.2/backtest_dashboard.html` or `http://localhost:8000/4.0/backtest_dashboard.html`.
The UI shell and the vendored JS ship in git; the data files are gitignored and written by the run. A missing data file leaves its view empty.

## Upgrading a clone of the 3.2-only repository

- The default release is now 4.0. Set `DDS_AGRIBALYSE_VERSION=3.2` in `.env` to keep working on 3.2 without the flag.
- Run outputs moved one level down: `registry/` to `registry/3.2/`, and the same for `cache/`, `dashboard/`, `unlinked/`, `to_review/` and `bw_package/`. Move your existing folders, or rerun from `dds-build-registry`.
- Your ecoinvent 3.9.1 snapshot under `source/` is still read as it is.
- The parameter overrides file is now `source/agribalyse-3.2-parameter-overrides.csv`.
- Scores of 3.2 against the code before the 4.0 merge, same inputs: 17 of 19 indicators are unchanged. Water use moves on 160 of 2,451 products (by more than 1 point of the difference to ADEME on 12 of them: maize oil, candies, honey, duck) and freshwater ecotoxicity on 57 (under 0.1 point).

## Layout

```
source/                inputs and the randonneur packages we publish (licensed files gitignored)
cache/<version>/       parquet caches, importer pickle, scoring packages (gitignored)
registry/<version>/    built MappingRegistry parquets, the single mapping truth (gitignored)
dashboard/<version>/   the dashboard page in git; run reports, audit logs and view data gitignored
to_review/<version>/   human-review artifacts
unlinked/<version>/    residual unlinked exports
bw_package/<version>/  Brightway export (gitignored, EULA-guarded)
scripts/               maintainer scripts that derive the 4.0 source artifacts
src/                   the package, flat layout (cli/, config/, registry/, matching/, scoring/, reporting/, bw_export/, ...)
tests/                 pytest suite (unit + integration; slow tests opt-in with -m slow)
```

What differs between the releases in code is in one place, `src/config/releases.py`.

## Licence

Code: MIT ([LICENSE](LICENSE)). `source/biosphere3-flows.json` holds ecoinvent's elementary-flow
list from the ecoinvent Data Glossary, available under the
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). All other ecoinvent
data is licensed under the ecoinvent EULA and never ships in this repo; regenerated files stay
local. See [BOOTSTRAP.md](BOOTSTRAP.md).

Agribalyse 3.2 is published by ADEME under the Etalab Open Licence 2.0; the shipped CSVs are ADEME's
exports without their embedded ecoinvent datasets. The flow list fetched by
`dds-fetch-harmonised-flows` is Brightway Flows 1.1.0,
[doi:10.5281/zenodo.23554066](https://doi.org/10.5281/zenodo.23554066), under ODbL.
