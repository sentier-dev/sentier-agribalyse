# AGRIBALYSE 4.0: import and build

ADEME released AGRIBALYSE 4.0 on 2 December 2026. It is built on ecoinvent 3.11. The import has read it since 3 December: ADEME's export of the inventory ships in the repository without the ecoinvent datasets it carried, so a clone and an ecoinvent 3.11 licence are enough. On 3 December we ran the import on two source files: the one in the repository, and ADEME's full export, which is licensed. The climate check asks whether at least 99% of the foods fall within 5% of ADEME’s published result.

<!-- source comparison 4.0 -->

| AGRIBALYSE 4.0 input | Foods within 5% of ADEME | Outside tolerance | 99% target |
|---|---|---:|---|
| Distributable source | 2,423 of 2,452 (98.82%) | 29 | Missed |
| Full licensed source | 2,427 of 2,452 (98.98%) | 25 | Missed |

The 99% target needs 2,428 of the 2,452 foods. Both builds ran on 3 December 2026, on revision `90d5b39` and the ecoinvent 3.11 cut-off release. Their characterisation factors of EF 3.1 came from ecoinvent's published mapping of EF 3.1 to ecoinvent 3.11, as in the run below, [EF v3.1_mapped_3.11.csv](https://github.com/ecoinvent/lcia/blob/60e188cb948944cd8466cd4dfdf2757a9d4df8b5/3.11/methods_mapped/EF%20v3.1_mapped_3.11.csv) (CC BY-NC 4.0), not from the methods workbook that `dds-bootstrap-ecoinvent` downloads with a licence. The two were not compared for 3.11.

<!-- end source comparison 4.0 -->

ADEME's public release holds the results by food and by farm product, the metadata, the data quality matrix and the reports, among them the report of what changed in 4.0; it holds no inventory. Its results by food are in the repository: 2,452 foods with the 16 indicators of the EF method and three parts of climate change, and no single score. They are the values the climate check compares with. [See the release](https://doi.org/10.57745/8DDAKF) · [Search its foods](browse.md).

The repository holds `source/AGB40_ecoinvent_free.CSV.xz`: ADEME's SimaPro export of 20 October 2026, prepared by EVEA, with EVEA's corrections of November applied, and without the 3,054 of its 22,172 processes that copy or adapt an ecoinvent dataset. The import rebuilds the adapted ones from your own ecoinvent 3.11 and from recipes that hold only ADEME's changes, never an ecoinvent amount; nine have no recipe yet.

The replay below is the build of 16 December 2026: all six stages, on a licensed machine and from an empty cache, at revision `a1b4a7d` of this repository. It uses the distributable source. “Compare results” below shows every food beside ADEME's result, and [Known points](known-points.md) explains the differences whose cause we found.

<!-- generated: last-run -->

## Reproduce the inventories

This site offers no files of a build. The files a run writes stay on the licensed machine it ran on, because they are joined with ecoinvent there. Run the import yourself as described below.

ADEME's results by food are in the repository: `source/AGRIBALYSE4.0_reference_synthese_raw.parquet`, the sheet “Synthese 4.0” of ADEME's food workbook, every cell as published. Source: ADEME, AGRIBALYSE 4.0, last updated 2 December 2026, [Licence Ouverte / Etalab Open Licence 2.0](https://www.etalab.gouv.fr/licence-ouverte-open-licence).

## What you need

The [source register](sources.md) identifies the public inputs.

| What | Where it comes from |
|---|---|
| ADEME's export of AGRIBALYSE 4.0 | In the repository, `source/AGB40_ecoinvent_free.CSV.xz`, without the ecoinvent datasets it carried. ADEME's public release of 2 December 2026 holds no inventory. |
| ADEME's results of AGRIBALYSE 4.0 | In the repository: `source/agribalyse-4.0/manifest.json` names every file of the release and of the five datasets ADEME published with it, with its checksum. `python3 -I scripts/agribalyse_release.py fetch` downloads them and checks each one. |
| The list of elementary flows | `dds-fetch-harmonised-flows` downloads it once (Brightway Flows, under the ODbL). |
| ecoinvent 3.11 | Your own licence. `dds-bootstrap-ecoinvent` downloads it with your login, once. The repository holds no ecoinvent data, and a guard refuses to commit any. |
| The EF 3.1 methods | Read by the import from their published sources. |
| The import | This repository: the code, the curated mappings and the tests. 4.0 is the release it reads by default. |

## Import and build it yourself

```sh
git clone https://github.com/sentier-dev/sentier-agribalyse.git
cd sentier-agribalyse
uv sync --extra test --extra bootstrap
uv run dds-bootstrap-ecoinvent
uv run dds-fetch-harmonised-flows
```

`dds-bootstrap-ecoinvent` reads `ECOINVENT_USERNAME` and `ECOINVENT_PASSWORD` from `.env`. Then follow the steps below; every command runs AGRIBALYSE 4.0 unless told otherwise. `python3 -I scripts/agribalyse_release.py fetch` downloads the rest of ADEME's public release and checks each file. [AGRIBALYSE-4.0.md](../AGRIBALYSE-4.0.md) is the guide to this release, [BOOTSTRAP.md](../BOOTSTRAP.md) covers the files that come from your ecoinvent licence, and [the import reference](../IMPORT.md) has every command with its options.

## The steps, from ADEME's export to a build

| Stage | What happens | What it needs |
|---|---|---|
| 1. ADEME's export | The export of 4.0 is unpacked, compared with the checksum recorded beside it, and its processes are counted. The checksum and process count are checked against the manifest. | Nothing: it is in the repository |
| 2. Licensed files | The run reads the background and method snapshots of ecoinvent 3.11, prepared under the local licence by `dds-bootstrap-ecoinvent`, as [BOOTSTRAP.md](../BOOTSTRAP.md) describes. | An ecoinvent 3.11 licence |
| 3. Registry | `dds-build-registry` and the four builders after it put every mapping, flow list and factor table under `source/` into one registry. Every later stage reads the registry. | The files of stage 2 |
| 4. Link | `dds-link-all` reads ADEME's export, applies the curated mappings, rebuilds the datasets ADEME adapted from ecoinvent, and resolves supplier and elementary-flow links. It writes the linked system and a report of the run. | The registry |
| 5. Score | `dds-backtest` scores every mapped product with the 19 headline EF 3.1 methods and compares each score with ADEME's results of 4.0, which the repository holds. `dds-compare-cfs` and `dds-build-flow-decomp` write the data of the dashboard, which shows each score beside ADEME's. | The linked system |
| 6. Export | `dds-build-bw-package` writes a local Brightway package. `dds-build-skeleton` strips the licensed columns from a separate scoring package. The run refills it and compares its matrices and scores with the original. | The linked system |

Keep what the build was made from beside it: the release, the hashes of the source files, the background version, the method source, the mappings and any parameter overrides. [How builds are checked](../community/build-validation.md) says what the checks on a build cover and what they do not.

See [Mapping](mapping.md) for the rules the import applies and [Inventory quality](../community/build-validation.md) for the evidence about the resulting inventory.

## What stays on your machine

- ADEME's full export, with the ecoinvent datasets it carries, and everything derived from the ecoinvent background: the snapshots, the factor tables keyed by ecoinvent flows, the scoring caches and the Brightway package.
- Anything from a release that ADEME has not published.

The repository's `.gitignore` and its pre-commit guard keep these files out of a commit. [Data and terms](../community/data-and-attribution.md) says which terms apply to what.

## Apply a contribution

A [contribution](contributions.md) is applied in your own build, beside the unchanged one. Work in a separate checkout with its own source, cache, registry and output folders. Keep the background, the units, the allocation, the boundary, the geography and the method the same in both builds, unless the contribution is about one of them. [Application and testing](../community/application-and-testing.md) describes the comparison.
