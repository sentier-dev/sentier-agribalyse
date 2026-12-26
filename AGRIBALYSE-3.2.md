# Agribalyse 3.2

Agribalyse 3.2 (ADEME) on ecoinvent 3.9.1 cutoff, scored with the 19 headline EF v3.1 methods and checked against ADEME's published reference scores.
This page holds what is specific to 3.2. Installation, the command list and the shared concepts are in the [import reference](IMPORT.md); the 4.0 release is described in [AGRIBALYSE-4.0.md](AGRIBALYSE-4.0.md).

| | |
|---|---|
| Select it with | `--agribalyse-version 3.2` on any command, or `DDS_AGRIBALYSE_VERSION=3.2` in `.env` |
| ecoinvent | 3.9.1 cutoff, your own licence |
| Inventories in git | `source/AGB32_ecoinvent_free.CSV.xz` |
| Reference | ADEME's published 3.2 scores, `source/AGRIBALYSE3.2_reference_synthese_raw.parquet` |
| Run folders | `registry/3.2/`, `cache/3.2/`, `dashboard/3.2/`, `unlinked/3.2/`, `to_review/3.2/`, `bw_package/3.2/` |
| Brightway project of the export | `agribalyse-ef31` |

## Workflow

The examples set the version once for the shell. Passing `--agribalyse-version 3.2` to each command does the same.

```bash
export DDS_AGRIBALYSE_VERSION=3.2
uv sync --extra pardiso --extra bootstrap
uv run dds-bootstrap-ecoinvent           # once: ecoinvent 3.9.1 with your login, see BOOTSTRAP.md
uv run dds-fetch-harmonised-flows        # once
uv run dds-build-registry
uv run dds-build-ef-flows-registry
uv run dds-build-biosphere-catalog
uv run dds-build-method-cfs-registry
uv run dds-build-ecoinvent-catalog
uv run dds-link-all
uv run dds-backtest
uv run dds-compare-cfs                   # dashboard: CF comparison tab
uv run dds-build-flow-decomp             # dashboard: drill-down
uv run python -m http.server 8000 --directory dashboard
```

Then open `http://localhost:8000/3.2/backtest_dashboard.html`.
The dashboard shows every product score against ADEME's reference, a CF comparison tab and a drill-down per product and indicator.
`uv run dds-build-product-reasons` adds LLM notes to the outlier cells (optional).
`uv run dds-build-bw-package` writes the Brightway export to `bw_package/3.2/` (needs the `bw` extra).

After replacing the SimaPro CSV, repeat from `dds-link-all`; the parse cache notices the new file.

## What is in the repository, and what is rebuilt on your machine

ADEME's SimaPro export of Agribalyse 3.2 embeds 2,474 ecoinvent datasets as process blocks: 2,264 named `… - Copied from Ecoinvent U` (the dataset as it is) and 210 named `… - Adapted from Ecoinvent U` (the dataset with a few values changed by ADEME; about 95% of the amounts of the unit processes are still ecoinvent's). One more block is an aggregated inventory derived from an ecoinvent dataset whose name carries neither marker (`Thermoforming, with calendering {CA-QC}| production | Cut-off, S - adapted for maple syrup U`); it is listed in `source/agribalyse-3.2-strip-additional-processes.json`. It is not rebuilt: its one consumer, `Syrup, maple, at packaging {CA} U` (0.015 kg per kg), loses that input, which `unlinked/3.2/technosphere_unlinked.json` reports. All of these are licensed ecoinvent data, so the export cannot be published as is.

What ships is `source/AGB32_ecoinvent_free.CSV.xz`: the same export with those 2,475 blocks removed, 17,965 processes kept, every other byte untouched. Four small files describe what was removed, with no ecoinvent amount:

- `source/agribalyse-3.2-stripped-ecoinvent-processes.json`: each removed block by SimaPro identifier, type, marker and sha256.
- `source/agribalyse-3.2-copied-unit-processes.json`: the SimaPro names of the 125 removed `Copied from Ecoinvent` blocks that were unit processes.
- `source/agribalyse-3.2-adapted-processes.json`: one recipe per adapted dataset, 206 of the 210. A recipe names the ecoinvent activity the dataset starts from and says what ADEME changed: the exchanges removed, the exchanges drawn from another provider, and the lines whose amount is ADEME's own (573 of some 16,000 lines). An exchange ADEME left alone is not mentioned.
- `source/agribalyse-3.2-adapted-aggregated-datasets.json`: for the 22 adapted datasets that are aggregated inventories, ADEME's adaptation as ADEME states it ("electricity, medium voltage {FR}", "inputs relative to printing have been removed"), in terms of the inputs of the source activity. The recipes of those 22 are made from it.

The pipeline puts the removed datasets back from your own ecoinvent 3.9.1:

- An input that pointed at an aggregated copy is linked to the same ecoinvent activity.
- The 125 copied unit processes (market mixes, crops, seeds) are rebuilt from your ecoinvent exchanges. Inside the Agribalyse library they are what connects ADEME's adapted datasets to everything else, so each rebuilt input goes to the adapted dataset when there is one, to another rebuilt process when it was a unit copy, and to ecoinvent otherwise. Two of the 125 are ADEME's combustion extracts (air emissions of a transport dataset per kilogram of fuel) and are rebuilt the same way.
- The adapted datasets are rebuilt from their recipes: every exchange of the source activity comes from your ecoinvent except the ones the recipe removes, an exchange the recipe repoints keeps ecoinvent's amount with ADEME's provider, and ADEME's own lines are added. Without an ecoinvent licence there is nothing to rebuild them from.
- SimaPro files several ecoinvent activities under one shortened name. A rebuilt process follows the block the library actually holds under that name.

Four adapted datasets have no recipe and are listed under `not_rebuilt` in the recipes file with the reason: one coffee and one vanilla dataset where most values differ from the ecoinvent source, one heat dataset whose source is not named, one dairy dataset that carries SimaPro parameters. An input that pointed at one of them is linked to the ecoinvent activity of the same name, or stays unlinked (1 input). Three of the 22 aggregated datasets are only approximated (their `note` says how): ADEME's change is not stated precisely enough for the Canadian metal working dataset, the aluminium remelter and the air-dried sawnwood.

Every other input is linked. Eleven `recycling of …` treatments are empty in the cut-off model and are dropped without effect.

Which file is read:

- `source/AGB32_final.CSV` (ADEME's full export), when you have it. It is gitignored and the guard refuses it.
- Otherwise the shipped archive, decompressed once into `cache/`.
- `dds-link-all --csv ecoinvent-free` reads the shipped archive although the full export is there. Use `--csv full` to require the full export.
- `dds-run-end-to-end` accepts the same `--csv` choices when linking. Without the option it follows the last link's choice, as do the parameter commands when they read the CSV. On a fresh run they use `auto`.

`dashboard/3.2/run_report.json` records the variant under `stages.csv_source` and the rebuilds under `stages.unit_copy_rebuild` and `stages.adapted_rebuild`.

Share of the 2,451 backtested products within ±5% of ADEME's reference, shipped file against full export:

| | Shipped | Full |
|---|---|---|
| Climate change | 99.7% | 99.8% |
| Climate change, fossil / biogenic / land use change | 99.4% / 99.8% / 99.8% | 99.5% / 99.8% / 100.0% |
| Ozone depletion | 99.9% | 100.0% |
| Ionising radiation | 99.9% | 100.0% |
| Photochemical ozone formation | 100.0% | 100.0% |
| Particulate matter | 98.8% | 98.8% |
| Acidification | 93.6% | 93.6% |
| Eutrophication, freshwater / marine / terrestrial | 99.8% / 99.8% / 96.2% | 100.0% / 100.0% / 96.2% |
| Land use | 98.4% | 100.0% |
| Energy resources / material resources | 100.0% / 100.0% | 100.0% / 100.0% |
| Human toxicity, non-carcinogenic | 93.6% | 93.2% |
| Ecotoxicity, freshwater | 96.0% | 52.7% |
| Human toxicity, carcinogenic | 36.1% | 44.5% |
| Water use | 23.8% | 29.7% |
| **All 19 indicators** | **91.3%** | **89.9%** |

The two variants differ on freshwater ecotoxicity, carcinogenic toxicity and water use for one reason: with the shipped file the ecoinvent background keeps its own sub-compartments and locations, where the embedded copies are aggregated blocks. Checked against SimaPro's own factors on the embedded copies, the ecoinvent route is the closer one on those three indicators. It moves the product scores toward ADEME's reference on ecotoxicity and away from it on carcinogenic toxicity and water use, two indicators that were already the weakest. The few products that move on the other indicators use one of the datasets that are approximated or not rebuilt.

Maintainers holding the full export rebuild the archive, its manifest and the unit-process names with `uv run dds-strip-ecoinvent`, and the recipes with `uv run dds-derive-adaptations`. The strip fails if any process of the aggregated-process deletion list survives; the commit guard refuses an archive that still holds a `Copied from` or `Adapted from Ecoinvent` block; `tests/integration/test_adapted_recipes_shipped.py` checks that no amount written in a recipe is an amount of its ecoinvent source; and `tests/integration/test_ecoinvent_free_csv_shipped.py` audits the committed files.

## Parameters

Agribalyse 3.2 has 577 SimaPro parameter names across 13,725 processes, packaging stage included. They are edited with `dds-set-parameter`, see [Changing parameters](IMPORT.md#changing-parameters-no-simapro-required) in the import reference. For structural edits, re-export from SimaPro to `source/AGB32_final.CSV`, then `uv run dds-link-all`, `dds-backtest`. The CSV parse cache records a hash of the file it was parsed from, so the new export is parsed again.
