# Public site

The site is built from the records, not written by hand: one page per finding and per contribution, a page per AGRIBALYSE release, the overview, what changed, and the pages of prose named in `site/config.json`.

```sh
uv run --frozen scripts/inventory_quality.py --check
uv run --no-project --python 3.12 --with markdown==3.7 --with 'sentier-diagnostics @ git+https://github.com/sentier-dev/sentier-diagnostics@4fa50c94cd364abf40503cbc43b6656609d2375a' python scripts/build_site.py --last-run site/licensed-run.json --offline --out _site
uv run --no-project --python 3.12 python scripts/check_site.py _site
python3 -m http.server 8765 --bind 127.0.0.1 --directory _site
```

`_site/` is ignored. ADEME's export, the ecoinvent background, scoring caches and Brightway packages are never build inputs, and `check_site.py` refuses data file types. The site links to the local rebuild instructions. AGRIBALYSE is built on a licensed background.

## Compare locally scored products

The public Comparison page shows every food of AGRIBALYSE 4.0 across 19 impact indicators: ADEME's published score, the first import and the current one. In the catalogue, **ADEME impact results** shows the reference values from ADEME’s food workbook. Refresh both with `uv run --with pandas --with pyarrow python -I scripts/build_catalogue.py`.

The comparison is made from two licensed builds from the distributable export: the first import of 3 December and the build that `site/licensed-run.json` records.

```sh
uv run --no-project --python 3.12 --with markdown==3.7 --with pandas --with pyarrow --with 'sentier-diagnostics @ git+https://github.com/sentier-dev/sentier-diagnostics@4fa50c94cd364abf40503cbc43b6656609d2375a' \
  python scripts/compare_builds.py --first "$FIRST" --current "$CURRENT" --out chain.json \
  --public-foods site/assets/food-scores-4.0.json --results-csv food-comparison-4.0.csv
```

Each checkout must keep its run report and its scored Parquet. The script checks the fingerprint of the export and the product identifiers. Place the public chain in the run record and update the two checksums of the comparison in `site/config.json`. `scripts/source_comparison.py` writes the table of the two source files on the Build page from `site/assets/source-comparison-4.0.json`.

The design follows [Départ de Sentier's website](https://www.d-d-s.ch/): the green logo from [Depart-de-Sentier/dds-logo](https://github.com/Depart-de-Sentier/dds-logo) by Sylvain Prevost (CC BY 4.0), and Nunito from [Google Fonts](https://github.com/google/fonts/tree/main/ofl/nunito) under `site/assets/OFL.txt`.

## Deployment

[The Site workflow](../.github/workflows/pages.yml) deploys to GitHub Pages after a push to `main`, once a day, and when an issue is opened, closed or reopened. It needs **Settings → Pages → Source: GitHub Actions** and the repository variable `PAGES_ENABLED` set to `true`; without that variable the upload and deploy steps are skipped. Pull requests are built and checked by [the Checks workflow](../.github/workflows/checks.yml), without the network and without deploying. A copy that another repository builds, such as a fork, says on every page that it is not the published site.

Not here yet: the two workflows of sentier-bafu that write to issues. Intake proposes a record as a pull request when an issue is filed with the finding form, and Sync keeps the labels of finding issues in line with the records. Their scripts, `scripts/intake.py` and `scripts/sync.py`, are among the shared files and are tested here on the finding form; the workflows that run them are added when the first findings arrive and a maintainer has agreed to the permissions they need. Until then a maintainer writes a finding's record by hand, from the [template](../community/templates/finding.json).

Pages reads the reviewed run record in `site/licensed-run.json` and the matching food table in `site/assets/food-scores-4.0.json`.
