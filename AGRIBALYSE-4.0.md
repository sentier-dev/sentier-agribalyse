# Agribalyse 4.0

AGRIBALYSE 4.0 (ADEME, SimaPro export prepared by EVEA) on ecoinvent 3.11 cutoff, scored with the EF v3.1 methods.
A clone and an ecoinvent 3.11 licence are enough: no file has to be requested from ADEME.
This page holds what is specific to 4.0. Installation, the command list and the shared concepts are in the [import reference](IMPORT.md); the 3.2 release is described in [AGRIBALYSE-3.2.md](AGRIBALYSE-3.2.md).

| | |
|---|---|
| Select it with | nothing (4.0 is the default), or `--agribalyse-version 4.0` |
| ecoinvent | 3.11 cutoff, your own licence |
| Inventories in git | `source/AGB40_ecoinvent_free.CSV.xz` |
| Reference | ADEME's published 4.0 results by food, `source/AGRIBALYSE4.0_reference_synthese_raw.parquet`, which `dds-backtest` compares with. The Δ vs EVEA view of the dashboard is built from the results by product computed by EVEA in SimaPro, `source/Impacts AGB40 final.xlsx` (2,452 foods, export of 20 October 2026) |
| Run folders | `registry/4.0/`, `cache/4.0/`, `dashboard/4.0/`, `unlinked/4.0/`, `to_review/4.0/`, `bw_package/4.0/` |
| Brightway project of the export | `agribalyse-4.0-ef31` |

## Workflow

```bash
uv sync --extra pardiso --extra bootstrap
uv run dds-bootstrap-ecoinvent           # once: ecoinvent 3.11 with your login, see BOOTSTRAP.md
uv run dds-fetch-harmonised-flows        # once
uv run dds-build-registry
uv run dds-build-ef-flows-registry
uv run dds-build-biosphere-catalog
uv run dds-build-method-cfs-registry
uv run dds-build-ecoinvent-catalog
uv run dds-link-all
uv run dds-backtest
uv run dds-build-score-views             # dashboard data: emissions.csv, vs_evea.csv
uv run dds-build-flow-decomp             # dashboard: drill-down
uv run python -m http.server 8000 --directory dashboard
```

Then open `http://localhost:8000/4.0/backtest_dashboard.html`.
The dashboard has two data views, **Emissions** (absolute EF v3.1 scores per kg product) and **Δ vs EVEA 4.0** (our scores against EVEA's 4.0 results), plus a **Distributions** tab.
Both views are built from a clone alone: EVEA's results sheet ships in `source/`.
`uv run dds-build-product-reasons` adds LLM notes to the outlier cells (optional).

## What is in the repository, and what is rebuilt on your machine

- `source/AGRIBALYSE4.0_reference_synthese_raw.parquet` holds ADEME's published results by food: the sheet "Synthese 4.0" of `AGB 4.0 Tableur Produits Alimentaires.xlsx` (sha256 `f2df009801de2dd278ff75c98b036df533d987f960e999b7a77a55734985a79d`), every cell kept as text, 2,452 foods with the 16 EF 3.1 indicators and the three parts of climate change, and no single score. Source: ADEME, AGRIBALYSE 4.0, released 2 December 2026, [doi:10.57745/8DDAKF](https://doi.org/10.57745/8DDAKF), [Licence Ouverte / Etalab 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence). Its columns differ from the 3.2 sheet (no season code, no single score), so each release names its own layout in `src/config/releases.py`, and the backtest refuses a sheet whose indicators are not where the release says.
- `source/AGB40_ecoinvent_free.CSV.xz` holds the AGRIBALYSE 4.0 inventories (19,118 process blocks). Every block that is a copy of an ecoinvent dataset, or ADEME's adaptation of one, has been removed from it (3,054 blocks).
- The copies are linked to the datasets of your own ecoinvent 3.11.
- ADEME's adapted datasets are rebuilt at link time from your ecoinvent and `source/agribalyse-4.0-adapted-processes.json`, which holds ADEME's changes only (what was removed, drawn from another provider, or added) and no ecoinvent amount.
- No ecoinvent amount and no ecoinvent dataset documentation is in the repository. `.gitignore` and the `.githooks/pre-commit` guard keep it that way. Never force past the guard.

See [BOOTSTRAP.md](BOOTSTRAP.md#agribalyse-40-maintainer-side) for the details and for the maintainer-side tools.

### How close the results are

Measured on 2,436 products against the AGRIBALYSE 4.0 results computed by EVEA in SimaPro (ecoinvent 3.11 cutoff):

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

- Nine adapted datasets are not rebuilt (`not_rebuilt` in `source/agribalyse-4.0-adapted-processes.json`): three background datasets of the maple syrup inventories, polylactide granulate and scrap steel to inert landfill (ecoinvent 3.11 no longer has their source), the French dairy wastewater treatment, a trellis system, a mustard proxy and small-fish canning. Their consumers are listed in `unlinked/4.0/technosphere_unlinked.json` after a run (about 70 inputs out of 180,000).
- Canned mussels and canned salmon are about 25 to 30 % above the reference on climate change; coconut and persimmon about 5 to 7 % below. Not explained yet.
- Datasets held by ADEME as aggregated inventories are rebuilt as unit processes in your ecoinvent, from ADEME's description of what was changed.

## Parameters

AGRIBALYSE 4.0 has 904 SimaPro parameter names across 15,092 processes, packaging and retail transport included. They are edited with `dds-set-parameter`, see [Changing parameters](IMPORT.md#changing-parameters-no-simapro-required) in the import reference. Process codes are the SimaPro identifiers (`AGRIBALU…`), listed in `registry/4.0/activity_catalog.parquet`. Example: `uv run dds-set-parameter Packaging_Weight 0.03 --product AGRIBALU000000003110412` (stuffed green olives, at supermarket).

For structural edits, re-export from SimaPro to `source/AGB40_WO_EI.CSV` (it then takes precedence over the shipped archive; `dds-link-all --csv ecoinvent-free` reads the archive although it is there), then `uv run dds-link-all`, `dds-backtest`. The CSV parse cache records a hash of the file it was parsed from, so the new export is parsed again. A new ADEME/EVEA export also needs the deletion artifacts re-derived, see [BOOTSTRAP.md](BOOTSTRAP.md#agribalyse-40-maintainer-side).

## Use AGRIBALYSE 4.0 in Activity Browser

This is the route for an Activity Browser (AB) or plain Brightway user who wants the linked AGB 4.0 x ecoinvent 3.11 system as a normal bw2data project, without touching this repo's Python stack afterwards. It takes about 30 minutes end to end and needs your own ecoinvent 3.11 licence (nothing licensed ships in this repo, so there is no download link).

**What you get:** one bw2data project, `agribalyse-4.0-ef31`, holding the activities database (all AGB 4.0 processes plus the ecoinvent 3.11 background they use), its biosphere, and the EF v3.1 methods including the AWARE water corrections. Scores in AB equal this pipeline's scores: the export refuses to write unless stock `bw2calc` reproduces them, and the importer re-checks a sample in your own environment.

### 1. Build the linked system once (this repo, its own environment)

Follow [Prerequisites](#prerequisites) and [Install](#install), then:

```bash
uv sync --extra test --extra pardiso --extra bw
uv run dds-bootstrap-ecoinvent    # once: ecoinvent 3.11 with your login, see BOOTSTRAP.md
uv run dds-fetch-harmonised-flows # once
uv run dds-build-registry
uv run dds-build-ef-flows-registry
uv run dds-build-biosphere-catalog
uv run dds-build-ecoinvent-catalog
uv run dds-build-method-cfs-registry
uv run dds-link-all
uv run dds-build-bw-package        # writes bw_package/4.0/ and parity-checks it
```

`dds-build-bw-package` ends with `parity check: PASS`. The `bw_package/4.0/` folder (about 40 MB) is the whole deliverable for the next step; it contains:

- `inventory/` and `methods/<slug>/`: `bw_processing` datapackages, scorable directly with `bw2calc` 2.x (`cd bw_package/4.0 && python run_example.py`), no project needed.
- `import_into_brightway.py`: the standalone importer for step 2. It imports nothing from this repo.
- `metadata/`: the activity, product and biosphere tables, the method list, `parity_samples.json` with expected scores, and `manifest.json` with the versions and the parity result.
- `README.md`: usage of the export on its own.

### 2. Import it from your Activity Browser environment

Run the importer with the Python that has AB or Brightway installed. It writes into your Brightway data directory with your `bw2data`, and installs nothing itself; both generations work (legacy `bw2data` 3.x as in `activity-browser` 2.11, and `bw2data` 4.x / bw2.5).
In a plain virtualenv with legacy `bw2data` 3.x, run `pip install "numpy<2" "pyarrow<26"` first: that `bw2data` needs NumPy 1, and pyarrow 26 needs NumPy 2 without declaring it. With `bw2data` 4.x, `pip install pyarrow` is enough.

```bash
conda activate <your-activity-browser-env>
conda install pyarrow                    # once; AB environments ship pandas without a parquet engine
cd bw_package/4.0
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
- `a parquet engine is installed ... but cannot be imported`: the printed import error says why. If it is pyarrow asking for NumPy 2 next to legacy `bw2data` 3.x, install `"pyarrow<26"` in the same environment and retry.
- `bw2io X cannot run next to bw2data Y`: your environment has bw2data 4 with an old bw2io. Run the printed `pip install -U "bw2io>=0.9.3"` and retry. The importer checks this before opening the project, so nothing is half-written.
- `project already has database(s)`: add `--overwrite`, or choose another `--project`.
- Parity fails: the export and the environment disagree. Rebuild `bw_package/4.0/` after `dds-link-all` and import again; do not hand-edit the export.
- Slow `--verify`: install `pypardiso` in the AB environment, or pass `--no-verify` once you have seen it pass.

> **EULA:** `bw_package/` contains ecoinvent LCI amounts composed from your locally regenerated `source/` data. It is gitignored and blocked by the pre-commit guard. Never commit, upload or hand it to someone without their own ecoinvent licence; they regenerate it with their own credentials from step 1.

## BAFU as background database

ADEME is preparing a version of AGRIBALYSE 4.0 whose background is the Swiss federal database BAFU-2026 instead of ecoinvent. `dds-compare-bafu-background` shows what that changes: it scores every dataset twice, once on your ecoinvent 3.11 and once with each ecoinvent dataset replaced as ADEME's mapping workbooks say, and writes the two scores side by side.

```bash
uv run dds-build-bw-package            # the linked AGB 4.0 x ecoinvent 3.11 system, see above
uv run --extra bw --extra pardiso --extra bafu dds-compare-bafu-background \
    --mapping "Mapping complete AGB x BAFU.xlsx" \
    --keep-list "AGB4.0 datasets to keep.xlsx"      # optional: default is every dataset
```

`--mapping` reads ADEME's complete workbook (sheet `Mapping <date>`). The earlier layout in two workbooks is still read with `--non-agri` and `--agri` instead.

The workbooks are ADEME's and are not part of this repository. BAFU-2026 is downloaded from [sentier-inventory](https://github.com/sentier-dev/sentier-inventory) by [sentier-brightway](https://github.com/sentier-dev/sentier-brightway) (sha256-pinned files; `--bafu-data-root` reads local checkouts instead). Nothing of ecoinvent is downloaded or shipped: the ecoinvent side is the export you built with your own licence.

What is written, in `dashboard/4.0/bafu_background/` (gitignored, the files hold scores derived from ecoinvent):

| File / sheet | Content |
|---|---|
| `agribalyse_ecoinvent_vs_bafu.xlsx` | Everything below, one sheet each, plus a README sheet with the inputs and checks. |
| `products` | One row per kept dataset: score on ecoinvent, score on BAFU and the difference in %, for 25 EF 3.1 categories. `climate_bafu_still_from_ecoinvent_pct` is the part of the BAFU-background climate score that still comes from ecoinvent datasets no mapping line covers. |
| `product_summary` | Per category: median and quartiles of the difference, share of datasets within 10 % and 25 %. |
| `climate_drivers` | For the 200 datasets whose climate score moves most: the replaced datasets that carry the shift. |
| `pairs` | One row per mapping line: impact of the replacement divided by the impact of the dataset it replaces, for the same quantity, with ADEME's grades and how much AGRIBALYSE uses the line. |
| `lines_not_applied` | Mapping lines we could not apply and why (dataset not found, target not found, unit not explained, second spelling of a dataset already mapped). |
| `unmapped_ecoinvent_inputs` | ecoinvent datasets the kept datasets still call after the swap. |
| `dashboard.json` | The same results for the dashboard page below. |

To look at the results, serve the folder and open the page:

```bash
python -m http.server 8000 --directory dashboard
# http://localhost:8000/4.0/bafu_background_dashboard.html
```

The page has three views: a heatmap of every dataset by impact category (difference in %, or the score on either background; search, product group, sort by column, click a row for the detail), the distribution of the difference per category, and how the mapping was applied (lines applied as written, lines repeating an earlier one, lines not applied and why).

How it works:

- **Same method on both sides.** Both backgrounds are characterised with the EF 3.1 factors of [sentier-methods](https://github.com/sentier-dev/sentier-methods). The ecoinvent-background scores here are therefore not the published AGRIBALYSE results, which use ADEME's SimaPro method file. On ecoinvent datasets the two methods agree within 1 % for most categories; particulate matter, carcinogenic toxicity and water use differ and should be read with care.
- **No merged database.** The AGRIBALYSE datasets are solved as one block, and what stands behind each outside input enters as a score per unit: the ecoinvent score, or the BAFU score times the conversion of the mapping line, or zero for `Dummy`. A replacement by another AGRIBALYSE dataset moves the input inside the block. With ecoinvent scores at the boundary the block reproduces the full system exactly; the run reports that gap (`block_method_max_gap`).
- **Conversion factors.** ADEME's factor is read as units of the replaced dataset per unit of the replacement (2.86 kg of ammonium nitrate per kg of nitrogen). Lines without a factor use the unit conversion (kWh to MJ, ha to m2).
- **Dataset names.** A dataset to replace is found by its Brightway code, then as an AGRIBALYSE dataset (product name first, process name when no product carries it), then through ADEME's name-to-ecoinvent table (a forced link wins), then by the SimaPro naming rule. BAFU processes are found by exact name and location. Several SimaPro names can be the same dataset in the linked system: the first line is applied, a later one is reported as a repeat when it gives the same replacement and as `other_replacement_than_earlier_line` when it does not.
