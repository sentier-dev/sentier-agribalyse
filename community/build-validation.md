# Inventory quality

How well does the rebuilt inventory represent one kilogram of the product it describes? A link identifies a supplier. The resulting inventory also depends on the amount purchased, the unit conversion, the choice of geography, any added or amended exchanges and the factors applied to emissions.

The measurements below cover the build from the distributable AGRIBALYSE source. A separate run checks how closely ADEME’s full licensed input reproduces the published climate scores. [Compare both inputs](../site/build-3.2.md).

<!-- inventory quality measurements -->

## Measured inventory checks

Revision `2f7f8f3`. The review has evidence for 2 of 3 equally weighted checks.

| Check | Result | Observation |
|---|---|---|
| Required climate factors | Pass | 1 of 1 audited climate methods covered the required greenhouse-gas flows. |
| Reproduction of climate results | Fail | 2,163 of 2,450 climate scores fall within 5% of ADEME (88.3%). The acceptance target is 99%. |
| Evidence for an EF data-quality rating | Absent | Rated 0 of 3 own criteria. |

### Reference outputs in the source inventories

Of 17,966 source processes, 16,168 have at least one named product or waste-treatment output with a unit and an explicit, finite, nonzero quantity. 0 fail this check and 1,798 have insufficient evidence. Co-products are assessed together within their process. A parameter or formula requires its evaluated quantity before it can pass. The unit’s suitability and the amount’s accuracy require further evidence.

### What the AGRIBALYSE source documents

Across 17,966 source processes, 482 declare geography, 459 declare technology and 478 declare a time period. 2,491 describe collection methods and 383 include a representativeness statement.

These counts locate evidence for a reviewer. Assigning a product rating requires a documented sampling or estimation basis, independently assessed fit to the product, and the modelling basis of the included datasets. The current review record has no verified ratings for those inputs.

<!-- end inventory quality measurements -->

## Which reference value was checked?

ADEME published corrected spreadsheet rows for seven packaging cases while the 3.2 software retained the earlier values. For a product-level comparison, identify the food, edition and row on both sides. Explaining the overall climate gap requires checking the affected products individually. [Release notice and CIQUAL codes](../site/earlier-reports.md#packaging-for-seven-foods).

## Trace the results

- [Mapping](../site/mapping.md) shows how many supplier links were resolved, where unit conversions were used and how many exchanges were dropped.
- The [Score stage](../site/build-3.2.md#run-step-5) records the climate acceptance test. Open Comparison in the Build navigation to follow differences across 19 EF 3.1 indicators.
- The [Export stage](../site/build-3.2.md#run-step-6) shows whether refilling the stripped package reproduces the original matrices and scores.

## What an Inventory Quality Score would assess

A product-level Inventory Quality Score (IQS) would trace the reference unit through the final inventory. For each material input, it would examine the supplier’s technological and geographical fit, the amount and unit, the source of the evidence and its uncertainty. An amendment or an added dataset needs the same review, including the exchanges it changes downstream.

A defensible assessment identifies the exact inventory revision, the criterion, the observed value, the expected value and its source. Missing evidence stays visible. This build publishes measured checks. A product-level IQS assessment remains open.

## Account for every changed row

Report process, production, technosphere and biosphere counts at the source, imported and served stages. Each change needs a unique id, transition, exchange kind, signed row-count delta, reason and evidence link. The audit fails if the measured delta differs from the recorded changes. An equal total alone does not establish parity: compare stable exchange identities, amounts, units, compartments and declared supplier locations as well.

Keep declared supplier geography separately from resolved target geography. Stable dataset identifiers should determine links where available; a link resolved by identifier does not erase contradictory source metadata. Preserve raw lifecycle and aggregation signals rather than burying them in comments or assuming a sector folder captures retirement.

AGRIBALYSE already records pre/post link coverage and matrix drops through its dangling-edge auditor. Keep those reports, the curated mapping revisions, parameter overrides and export-parity results with each candidate. The BAFU issue counts are not AGRIBALYSE thresholds; reproduce AGRIBALYSE's own source and served exchange identities.

## Check characterization, not just linking

For each method, list the emitted flow keys, the flow keys required by its documented policy, the actual factors and explicit exclusions with evidence. Use complete identities (database/code, compartment, unit and region as appropriate), not substance name alone. **A supplied zero factor counts as characterized; an absent factor does not.** Never infer fossil versus non-fossil methane or copy an AR6 factor into EF 3.1 without the method source.

The required-flow list must come from the measured final inventory and a cited method policy. This tool checks the submitted audit; it cannot prove that a manually supplied inventory list is complete. Named exception evidence is still subject to review.

```sh
python3 scripts/build_checks.py path/to/build-audit.json
```

Start with [the synthetic audit example](../community/templates/build-audit.json). It demonstrates the format; its values and hashes are synthetic and certify no dataset build. A failed audit exits nonzero.

### Integrated AGRIBALYSE audit

The scoring-package emission path audits the **final** biosphere rows against the method CF tables and catalog. For the headline climate-change method (a method key with the part `climate change`; the fossil, biogenic and land-use sub-indicators are not audited separately) it stops before emitting a package if a used CO2/CH4/N2O air-flow variant in the explicit core-gas policy has no source factor or a factor of zero, or a used flow lacks catalog identity. Non-finite and duplicate CF entries and duplicate catalog rows also fail. The receipt says `not_audited` rather than `passed`, with the reason in `not_audited_reason`, when the registry holds no such method or when no emitted flow was recognised as a core gas: each climate method records `core_gas_flows_checked`, and a pass needs it above 0. Both conditions stop package emission. The error gives the reason and the path to the receipt.

**A zero the method defines is not a missing factor.** EF 3.1 scores biogenic CO2 emissions to air as zero. The JRC table says so with explicit zero factors, but on its own flow identities; the ecoinvent flow the inventory emits (`Carbon dioxide, non-fossil`) has no row of its own. The audit reports such a flow under `zero_by_method_definition`, apart from `missing_core_gases`, and only while three things hold: the policy names the species, the catalog knows the method's flows for it, and every one of them carries a factor of exactly 0 in that method. If the method's table omits the species, lists it incompletely or gives it a factor, the flow is a missing factor again and the audit fails. Fossil CO2, methane and N2O are never excused this way, and a factor row that says 0 for one of them fails the audit as well (`zero_factor_core_gases`): it would score the gas zero as surely as no row.

The receipt is written to `dashboard/<version>/characterization_audit.json` (one per Agribalyse release) for every candidate whose audit returned a status, with the candidate's content hash. An audit that cannot be made and raises, because the catalog or a factor table is inconsistent, writes no receipt: the earlier one stays, and its content hash says which candidate it describes. It holds counts per method (characterized, explicit zero, uncharacterized; for the climate method also the core-gas flows it checked) and names only the core gases; it does not list the id of every flow a method leaves uncharacterized, which is most flows in most methods. When the status is `failed` or `not_audited`, no package is written and `run_report.json` is left exactly as the last successful run wrote it, so every command that follows it still finds the last emitted package. When it passes, the same counts are recorded in `run_report.json` under `stages.characterization_audit`.

This is a coverage gate, not a new method derivation: it assigns no factors and changes no source amounts. It does not cover every possible greenhouse gas or validate CF units and scientific correctness. The current adapter's existing complete input hash already includes CF tables and corrections; retain that exact identity alongside the portable summary.

Regression tests use synthetic CO2, methane and ammonia flows: unqualified methane cannot silently become zero, an explicit biogenic CO2 zero remains valid, and a method-defined zero is accepted only with the method's own zero rows. One test reads the public JRC table in `source/` and runs in CI. Further tests run against the built registry where a licensed user has it and are skipped elsewhere. No new baseline reproduction is claimed.

## Pin the inputs and the outputs

Keep source hashes and implementation revisions alongside actual SHA-256 hashes of output files. Hash the complete file bytes locally, for example with `shasum -a 256 path/to/output`.

The audit emits a **summary_sha256** over the dataset, scope, counts, changes, characterization audit, probes and applied packages. It ignores timestamps, serving locations and importer revisions, canonicalizes probe floats to 12 significant digits, and sorts unordered identity lists. That makes aggregate summaries comparable across rebuilds with negligible floating-point noise. It is a summary identity, **not a hash of the complete inventory** and not proof of numerical equivalence. The exact output-file hashes remain separate and may differ across platforms. Record score tolerances explicitly in the application test.

## Validate the contribution's actual claim

- **Import or mapping repair:** reproduce source identity and amounts; explain every added, removed, converted or redirected exchange; compare coverage and scores.
- **Representation/compression:** demonstrate lossless reconstruction within stated tolerances across the complete claimed columns, and score parity. A successful family round-trip alone is not an LCIA validation.
- **Disaggregation/reconstruction:** give the new inventory its own identity. Compare against the aggregated original; even a high mass-coverage ratio does not imply matching impacts.
- **Scenario or forecast:** hold scope fixed and record assumptions, uncertainty and held-out validation. A scenario is not automatically a correction of the provider's source dataset.

The published evidence includes scores for each food and the [AGRIBALYSE foreground inventory](../site/build-3.2.md#download-and-reproduce-the-inventories). Reviewers supply the ecoinvent background locally. Confidential partner evidence stays with its contributors. A passing technical check is not partner consensus; [the review workflow](workflow.md) records those decisions separately.
