"""ADEME's public release of AGRIBALYSE 4.0: fetch it, verify it, and take out its food results.

    python3 -I scripts/agribalyse_release.py fetch      # download into source/agribalyse-4.0/files/
    python3 -I scripts/agribalyse_release.py verify     # compare what is there with the manifest
    uv run python -I scripts/agribalyse_release.py synthese

ADEME published AGRIBALYSE 4.0 on 2 December 2026 on Recherche Data Gouv
(doi:10.57745/8DDAKF), under the Licence Ouverte / Etalab 2.0, with five companion datasets
published the day before. The release holds results, metadata and reports. It holds no
inventory: ADEME distributes the inventory through the SimaPro platform.

The committed manifest, source/agribalyse-4.0/manifest.json, names every file of the six
datasets with its size, md5 and sha256. `fetch` downloads the files into
source/agribalyse-4.0/files/, which git ignores. It checks each file against the
manifest and writes nothing it cannot verify. `verify` hashes what is there.

`synthese` writes the sheet "Synthese 4.0" of ADEME's food workbook to
source/AGRIBALYSE4.0_reference_synthese_raw.parquet. Every cell is kept as text, with the
column names "0", "1", and so on, as in the 3.2 file beside it. The columns of the two
releases differ: 4.0 has no column for the season and no single score. A reader must not
take one release's column numbers for the other's.

Source: ADEME, AGRIBALYSE 4.0, last updated 2 December 2026, Licence Ouverte / Etalab 2.0.
"""

import argparse
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "source" / "agribalyse-4.0"
MANIFEST = HERE / "manifest.json"
FILES = HERE / "files"
SYNTHESE = ROOT / "source" / "AGRIBALYSE4.0_reference_synthese_raw.parquet"
FOOD_WORKBOOK = ("agribalyse-4.0", "AGB 4.0 Tableur Produits Alimentaires.xlsx")
SHEET = "Synthese 4.0"
USER_AGENT = {"User-Agent": "sentier-agribalyse release fetch"}


def manifest():
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def wanted(record):
    """Each file to keep, as (dataset folder, file name, address, size, sha256). A tabular file
    that the repository ingested is served as a tab-separated copy; its original upload is
    fetched beside it, because the repository's md5 describes the original."""
    base = record["repository"]
    for dataset in record["datasets"]:
        for f in dataset["files"]:
            url = f"{base}/api/access/datafile/{f['id']}"
            yield dataset["folder"], f["name"], url, f["size"], f["sha256"]
            if "original" in f:
                o = f["original"]
                yield dataset["folder"], o["name"], url + "?format=original", o["size"], o["sha256"]


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def get(url):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=USER_AGENT), timeout=180) as r:
                return r.read()
        except OSError:
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))
    raise AssertionError("unreachable")


def fetch(into):
    bad = 0
    for folder, name, url, size, digest in wanted(manifest()):
        path = into / folder / name
        if path.is_file() and sha256(path.read_bytes()) == digest:
            print(f"kept    {folder}/{name}")
            continue
        data = get(url)
        if len(data) != size or sha256(data) != digest:
            print(f"REFUSED {folder}/{name}: {len(data)} bytes, not the file the manifest names", file=sys.stderr)
            bad += 1
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        print(f"fetched {folder}/{name} ({size / 1e6:.2f} MB)")
    return 1 if bad else 0


def verify(into):
    missing = differing = 0
    for folder, name, _, _, digest in wanted(manifest()):
        path = into / folder / name
        if not path.is_file():
            missing += 1
            print(f"missing   {folder}/{name}")
        elif sha256(path.read_bytes()) != digest:
            differing += 1
            print(f"DIFFERENT {folder}/{name}")
    total = sum(1 for _ in wanted(manifest()))
    print(f"{total - missing - differing} of {total} files match the manifest; {missing} missing, {differing} different")
    return 1 if missing or differing else 0


def synthese(into):
    workbook = into.joinpath(*FOOD_WORKBOOK)
    digest = next(d for f, n, _, _, d in wanted(manifest()) if (f, n) == FOOD_WORKBOOK)
    if not workbook.is_file() or sha256(workbook.read_bytes()) != digest:
        print(f"{workbook} is missing or not the file the manifest names; run fetch first", file=sys.stderr)
        return 1
    import pandas as pd  # the import's dependencies, not needed to fetch or verify

    sheet = pd.read_excel(workbook, sheet_name=SHEET, header=None, dtype=str)
    sheet.columns = [str(i) for i in range(sheet.shape[1])]
    sheet.to_parquet(SYNTHESE, index=False)
    print(f"{SYNTHESE.relative_to(ROOT)}: {sheet.shape[0] - 3} foods, {sheet.shape[1]} columns")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["fetch", "verify", "synthese"])
    parser.add_argument("--into", type=Path, default=FILES, help="where the files are kept (default: %(default)s)")
    args = parser.parse_args(argv)
    return {"fetch": fetch, "verify": verify, "synthese": synthese}[args.command](args.into)


if __name__ == "__main__":
    sys.exit(main())
