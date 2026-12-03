<p><img src="site/assets/dds-logo.svg" alt="Départ de Sentier" width="160"></p>

# AGRIBALYSE · a shared dataset workspace

**Reproduce the import. Bring contributions into application and testing. Build reviewed consensus and return actionable recommendations to ADEME.**

This public Sentier project combines the existing AGRIBALYSE adapter with a central space for partner evidence, hackathon contributions, candidate improvements and source-dataset discussions. The project spans releases; one adapter imports **AGRIBALYSE 3.2** with **ecoinvent 3.9.1** and **AGRIBALYSE 4.0** with **ecoinvent 3.11**, both scored with **EF 3.1**. Public participation requires no private or unreleased adapter.

[Import & use](IMPORT.md) · [AGRIBALYSE 3.2](AGRIBALYSE-3.2.md) · [AGRIBALYSE 4.0](AGRIBALYSE-4.0.md) · [Findings & shared lessons](community/findings.md) · [Evidence & testing](community/build-validation.md) · [Contribute](community/README.md) · [Consensus](community/workflow.md)

## Start with the existing adapter

The adapter imports ADEME's SimaPro CSV, links through a tiered MappingRegistry, registers the 19 headline EF 3.1 methods, backtests against reference results (ADEME's published scores for 3.2, EVEA's SimaPro results for 4.0) and exports a parity-checked Brightway package. Every command takes `--agribalyse-version 3.2` or `4.0`; the two releases never share a run folder. The detailed commands, prerequisites, solver setup, parameter tools and architecture are in [the import and application reference](IMPORT.md); what is specific to one release is in [AGRIBALYSE-3.2.md](AGRIBALYSE-3.2.md) and [AGRIBALYSE-4.0.md](AGRIBALYSE-4.0.md).

```sh
git clone https://github.com/sentier-dev/sentier-agribalyse.git
cd sentier-agribalyse
uv sync --extra test
```

ADEME's exports of both releases ship in the repository without their embedded ecoinvent datasets. Obtain the licensed background inputs (ecoinvent 3.9.1 for 3.2, 3.11 for 4.0) locally; follow [BOOTSTRAP.md](BOOTSTRAP.md) and [IMPORT.md](IMPORT.md). Source snapshots, background-derived CF tables, scoring caches and Brightway exports remain gitignored; the pre-commit guard also refuses the ones holding ecoinvent amounts, CFs or the dataset list. The code licence does not relicense those artifacts.

## Bring evidence, then test the claim

| Step | What belongs here |
|---|---|
| Canonical import | Source release, hashes, background version and reproducible adapter path |
| Partner contributions | Findings, curated mappings, parameter scenarios and process models |
| Application & testing | Isolated candidates, named exchange changes, coverage and equivalent-scope comparisons |
| Reviewed consensus | Actual reviewer decisions, objections and their disposition |
| Recommendations to ADEME | Agreed findings, delivery evidence and provider responses |

A **source finding** needs reproduction against the named AGRIBALYSE release. An **adapter defect** needs evidence of the transformation that introduced it. A **scenario** needs assumptions and application tests; it is not automatically a correction of ADEME's data. [Open a finding or discussion](https://github.com/sentier-dev/sentier-agribalyse/issues/new/choose), or start with [a contribution record](community/templates/contribution.json).

Reuse the existing MappingRegistry, parameter overrides, dangling-edge auditor, backtests and export parity verifier. The [application guide](community/application-and-testing.md) explains how to retain separate baseline and candidate builds.

## Shared lessons from the BAFU workspace

The [review ledger](community/findings.md) brings relevant lci-bafu-catalog lessons into AGRIBALYSE:

- Account for source, imported and served exchange counts through named changes.
- Audit final biosphere characterization separately from successful linking. A core greenhouse gas that would score zero (no factor, or a factor of 0) and an unlabelled emitted flow stop climate-method package emission. The one accepted zero is a species the method itself defines as zero (biogenic CO2 in EF 3.1), reported as such rather than as missing. The receipt is `dashboard/<version>/characterization_audit.json`; a failed audit or an audit without a headline climate method or recognised core-gas emission leaves `run_report.json` and the last emitted package untouched.
- Keep exact input/output hashes alongside a portable aggregate-summary identity. The summary is not a complete inventory fingerprint.
- Give reconstructed inventories separate identities and evidence. BAFU-specific values, prefixes and factor choices are not copied into AGRIBALYSE.

```sh
python3 scripts/community.py check
python3 -m unittest discover -s community/tests
python3 scripts/build_checks.py path/to/build-audit.json
uv run pytest -q
```

Read [build validation](community/build-validation.md) for the checks' precise scope and limitations. These additions were reviewed in [PR #6](https://github.com/sentier-dev/sentier-agribalyse/pull/6); synthetic tests do not establish a newly reproduced licensed baseline or new partner consensus.

## Documentation site

The responsive site shares Sentier's visual identity with [the BAFU / UVEK site](https://sentier-dev.github.io/sentier-bafu/). Its public pages cover import, findings, application tests and consensus. To see the site, build it with the command below.

The [Documentation workflow](.github/workflows/pages.yml) checks pull requests and is ready to publish from `main` at `https://sentier-dev.github.io/sentier-agribalyse/`. The canonical site becomes available after a maintainer enables **Settings → Pages → Source: GitHub Actions** and sets the repository variable `PAGES_ENABLED` to `true`; until then the workflow builds and checks the site and deploys nothing. Build locally with `uv run --no-project --with markdown==3.7 scripts/build_site.py`; see [site maintenance](site/README.md). Generated pages contain coordination material only, with no licensed inventory downloads.

## Data, credit and participation

Code: MIT, see [LICENSE](LICENSE). ADEME source material and ecoinvent backgrounds retain their applicable terms; [data and attribution](community/data-and-attribution.md) explains the artifact distinctions. Licensed inputs and confidential evidence stay local. Reviewer agreement and provider responses require evidence in [the workflow](community/workflow.md) and [recommendation tracker](community/recommendations/tracker.json).
