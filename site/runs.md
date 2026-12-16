# Build runs

## Reproducing the public download

On 19 November 2026 we extracted the [foreground kit](build-3.2.md#download-and-reproduce-the-inventories) into an empty directory and rebuilt it with a licensed ecoinvent 3.9.1 cut-off background. The published foreground and locally rebuilt background reproduced both inventory matrices. All 46,569 patched food scores agreed within the relative tolerance of 0.001%. The largest relative difference was 1.96 × 10⁻¹⁴ or less.

<pre tabindex="0"><code>technosphere: restored 130725 published coefficients; every joined coefficient verified
biosphere: restored 200208 published coefficients; every joined coefficient verified
Restored 19036 foreground processes against the locally supplied background
{"foods": 2451, "indicators": 19, "score_cells": 46569, "outside_relative_tolerance_1e-5": 0}</code></pre>

## Full-source verification

The same adapter revision, ecoinvent background and climate acceptance target were used for both inputs. The additional run read ADEME’s full licensed SimaPro export locally. [Compare the results by source](build-3.2.md).

<!-- full source checks -->

Run started **2026-11-18 23:31:27 CET** on revision `2f7f8f3`. The local Brightway export passed its sampled score check. The extracts below come from the climate and Brightway runs.

<pre tabindex="0"><code>    ok   the build read the full export
    ok   climate change within 5% of ADEME for at least 99% of products
  parity check: PASS (57 scores, max rel error 1.24e-15)</code></pre>

<!-- end full source checks -->

The shareable-package command stopped at its licence check when it found copied ecoinvent blocks in the full-source inventory. For the distributable input, the recorded run completed the export and recovered the original matrices and scores after refilling the package. [See its Export stage](build-3.2.md#run-step-6).

To reproduce the full-source run on a licensed machine, place ADEME’s full AGRIBALYSE 3.2 export at `source/AGB32_final.CSV` before running the import. The run report identifies the selected source. [Input selection](../IMPORT.md#the-agribalyse-csv).

## Run from the distributable source

The [six-stage terminal replay](build-3.2.md#the-last-run) follows the local build of AGRIBALYSE 3.2 on ecoinvent 3.9.1. Its stage timings, command outcomes and acceptance checks come from that execution.

The **Comparison** view under [Build](build.md) follows 2,451 reference products through five recorded steps. Select a food to see its published and rebuilt impact scores, or [download the foreground and reproduce them](build-3.2.md#download-and-reproduce-the-inventories). Its climate indicator uses the larger absolute score as the denominator and groups near-zero results separately. The run’s climate acceptance check uses ADEME’s score as the denominator and covers 2,450 foods with a non-zero reference.

- [Read the comparison with ADEME’s climate results](build-3.2.md#run-step-5).
- [Inspect the stripped-package and refill checks](build-3.2.md#run-step-6).
- [Read the public run record as JSON](api/v1/last-run.json).

The review run includes the changes proposed for [stripping and refilling the export](https://github.com/sentier-dev/sentier-agribalyse/pull/11), [the community workspace and data safeguards](https://github.com/sentier-dev/sentier-agribalyse/pull/12), and [the software licence](https://github.com/sentier-dev/sentier-agribalyse/pull/14). Each proposal links to its current upstream status.

## Automated checks

GitHub checks the checksum and process count of the distributable AGRIBALYSE export. The site keeps the licensed run above available when a new automated check finishes. [View the history of automated import checks](https://github.com/mklarmann/sentier-agribalyse/actions/workflows/import-run.yml).
