"""Refresh the public browse index using ADEME's open food tables and foreground metadata.

    python3 scripts/build_catalogue.py                      # AGRIBALYSE 3.2 (ADEME's API and the export)
    uv run --with pandas --with pyarrow python -I scripts/build_catalogue.py --release 4.0

Each release gives the foods, their results, and the names of the flows and parameters of its
foreground inventory. The names are read from ADEME's export as the repository ships it, without
the ecoinvent datasets it carried: names, compartments and units only, never an amount or a
parameter value. For AGRIBALYSE 4.0, whose public release holds no inventory, the foods and
results are read from the committed copy of the sheet "Synthese 4.0"
(scripts/agribalyse_release.py synthese) and written to site/assets/ademe-reference-4.0.json;
the names go to site/assets/agribalyse-catalogue-4.0.json.
"""

import csv
import hashlib
import json
import lzma
import math
import re
import sys
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
API = "https://data.ademe.fr/data-fair/api/v1/datasets/agribalyse-31-synthese"
FIELDS = ("Nom_du_Produit_en_Français", "LCI_Name", "Code_AGB", "Code_CIQUAL", "Groupe_d'aliment")
SECTIONS = re.compile(
    r"^(Resources|Emissions to air|Emissions to water|Emissions to soil|Input parameters|Calculated parameters)\n"
    r"((?:[^\n]+\n)+)", re.MULTILINE
)


# Stable indicator IDs shared with the step explorer and the corresponding ADEME API fields.
IMPACTS = {
    "climate": "Changement_climatique",
    "ozone": "Appauvrissement_de_la_couche_d'ozone",
    "radiation": "Rayonnements_ionisants",
    "photo_ox": "Formation_photochimique_d'ozone",
    "pm": "Particules_fines",
    "ht_nc": "Effets_toxicologiques_sur_la_santé_humaine___substances_non-cancérogènes",
    "ht_c": "Effets_toxicologiques_sur_la_santé_humaine___substances_cancérogènes",
    "acid": "Acidification_terrestre_et_eaux_douces",
    "e_fw": "Eutrophisation_eaux_douces",
    "e_m": "Eutrophisation_marine",
    "e_t": "Eutrophisation_terrestre",
    "ecotox": "Écotoxicité_pour_écosystèmes_aquatiques_d'eau_douce",
    "land": "Utilisation_du_sol",
    "water": "Épuisement_des_ressources_eau",
    "energy": "Épuisement_des_ressources_énergétiques",
    "mater": "Épuisement_des_ressources_minéraux",
    "cc_bio": "Changement_climatique_-_émissions_biogéniques",
    "cc_fos": "Changement_climatique_-_émissions_fossiles",
    "cc_luc": "Changement_climatique_-_émissions_liées_au_changement_d'affectation_des_sols",
}


def published_foods():
    with urlopen(API, timeout=30) as response:
        metadata = json.load(response)
    if "3.2" not in metadata["description"] or "Open Licence" not in metadata["license"]["title"]:
        raise ValueError("Check the release and terms of ADEME’s food table")
    schema = {field["key"]: field for field in metadata["schema"]}
    fields = [*FIELDS, *IMPACTS.values()]
    query = urlencode({"size": 1000, "select": ",".join(fields), "sort": "Code_AGB"})
    url = f"{API}/lines?{query}"
    rows = []
    scores = {}
    total = None
    while url:
        with urlopen(url, timeout=30) as response:
            page = json.load(response)
        if total is None:
            total = page["total"]
        for record in page["results"]:
            food = [str(record[key]).strip() for key in FIELDS]
            rows.append(food)
            values = [record.get(key) for key in IMPACTS.values()]
            if any(v is not None and not math.isfinite(v) for v in values):
                raise ValueError(f"Invalid public score for {food[2]}")
            scores[food[2]] = values
        url = page.get("next")
    if len(rows) != total or len(scores) != total:
        raise ValueError("Incomplete food table or duplicate AGRIBALYSE identifier")
    # Use the same English labels that readers see in the build comparison.
    run = json.loads((ROOT / "site/licensed-run.json").read_text())["diagnostics"]
    methods = {field["id"]: field for field in run["indicators"]}
    indicators = [
        {
            "id": key, "name": methods[key]["name"],
            "unit": schema[field]["description"].split("/kg de produit")[0].strip()
            or methods[key]["unit"],
        }
        for key, field in IMPACTS.items()
    ]
    return sorted(rows, key=lambda row: (row[1].casefold(), row[2])), {
        "edition": "3.2", "updated": metadata["dataUpdatedAt"][:10], "source": API,
        "indicators": indicators, "scores": scores
    }


# ADEME's export of each release as the repository ships it, and the checksum it must have: for
# 3.2 that of the reviewed build, for 4.0 the one its manifest records.
EXPORTS = {
    "3.2": "source/AGB32_ecoinvent_free.CSV.xz",
    "4.0": "source/AGB40_ecoinvent_free.CSV.xz",
}


def recorded_checksum(release):
    if release == "3.2":
        evidence = json.loads((ROOT / "site/inventory-quality-evidence.json").read_text())
        return evidence["source_sha256"], "the reviewed build"
    manifest = json.loads((ROOT / f"source/agribalyse-{release}-stripped-ecoinvent-processes.json").read_text())
    return manifest["stripped_csv"]["sha256"], "the file its manifest records"


def foreground_labels(release="3.2"):
    flows = set()
    parameters = set()
    with lzma.open(ROOT / EXPORTS[release], "rb") as stream:
        raw = stream.read()
    checksum, recorded = recorded_checksum(release)
    if hashlib.sha256(raw).hexdigest() != checksum:
        raise ValueError(f"Foreground export differs from {recorded}")
    processes = raw.decode("latin-1").replace("\r\n", "\n").split("\nProcess\n")
    for process in processes[1:]:
        # The stripped release still has empty process shells from other libraries.
        # Read only the release's own namespace, and never publish exchange or parameter values.
        if not re.search(r"^Process identifier\nAGRIBALU[0-9]+$", process, re.MULTILINE):
            continue
        inventory = process.partition("\nEnd\n")[0]
        for section in SECTIONS.finditer(inventory):
            kind = section[1]
            for row in csv.reader(section[2].rstrip("\n").split("\n"), delimiter=";"):
                if len(row) < 3 or not row[0].strip():
                    raise ValueError(f"Unexpected foreground metadata format in {kind}")
                if kind.endswith("parameters"):
                    parameters.add((row[0].strip(), kind.split()[0]))
                else:
                    flows.add((row[0].strip(), kind, row[1].strip(), row[2].strip()))
    if not flows or not parameters:
        raise ValueError("Missing foreground metadata")
    return sorted(flows), sorted(parameters)


# The sheet "Synthese 4.0": three rows of headings, then one row per food. Its columns 11-29 are
# the indicators of IMPACTS in the same order; the names below are the sheet's own, checked
# before anything is read, so a reordered sheet stops the build instead of mixing indicators.
# The sheet puts a no-break space before each colon, as French typography does.
SYNTHESE_40 = ROOT / "source/AGRIBALYSE4.0_reference_synthese_raw.parquet"
INDICATORS_40 = (
    "Changement climatique", "Appauvrissement de la couche d'ozone", "Rayonnements ionisants",
    "Formation photochimique d'ozone", "Particules fines",
    "Effets toxicologiques sur la santé humaine*\u00a0: substances non-cancérogènes",
    "Effets toxicologiques sur la santé humaine*\u00a0: substances cancérogènes",
    "Acidification terrestre et eaux douces", "Eutrophisation eaux douces", "Eutrophisation marine",
    "Eutrophisation terrestre", "Écotoxicité pour écosystèmes aquatiques d'eau douce",
    "Utilisation du sol", "Épuisement des ressources eau", "Épuisement des ressources énergétiques",
    "Épuisement des ressources minéraux", "Changement climatique - Biogenic",
    "Changement climatique - Fossil", "Changement climatique - Land use and Land use change",
)
FOOD_COLUMNS_40 = ("Code\nAGB", "Code\nCIQUAL", "Groupe d'aliment", "Sous-groupe d'aliment",
                   "Nom du Produit en Français", "LCI Name")


def published_foods_40():
    import pandas as pd  # only this release needs it

    sheet = pd.read_parquet(SYNTHESE_40)
    names, headings = sheet.iloc[1].tolist(), sheet.iloc[2].tolist()
    if tuple(names[11:30]) != INDICATORS_40 or tuple(headings[:6]) != FOOD_COLUMNS_40:
        raise ValueError("The sheet Synthese 4.0 is not laid out as this script reads it")
    units = [str(h).split("/kg de produit")[0].strip() for h in headings[11:30]]
    run = json.loads((ROOT / "site/licensed-run.json").read_text())["diagnostics"]
    methods = {field["id"]: field for field in run["indicators"]}
    indicators = [{"id": key, "name": methods[key]["name"], "unit": unit}
                  for key, unit in zip(IMPACTS, units, strict=True)]
    rows, scores = [], {}
    for record in sheet.iloc[3:].itertuples(index=False):
        cells = ["" if c is None else str(c).strip() for c in record]
        agb, ciqual, group, _, french, english = cells[:6]
        if not agb or agb in scores:
            raise ValueError(f"Missing or repeated AGRIBALYSE code {agb!r}")
        values = [float(c) if c else None for c in cells[11:30]]
        if any(v is not None and not math.isfinite(v) for v in values):
            raise ValueError(f"Invalid public score for {agb}")
        rows.append([french, english, agb, ciqual, group])
        scores[agb] = values
    return {
        "edition": "4.0", "updated": "2026-12-02", "source": "https://doi.org/10.57745/8DDAKF",
        "indicators": indicators, "scores": scores,
        "foods": sorted(rows, key=lambda row: (row[1].casefold(), row[2])),
    }


def write(name, data):
    path = ROOT / f"site/assets/{name}.json"
    with path.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    if sys.argv[1:] == ["--release", "4.0"]:
        reference_40 = published_foods_40()
        flow_rows, parameter_rows = foreground_labels("4.0")
        write("ademe-reference-4.0", reference_40)
        # the foods of 4.0 are in its reference file already; this file adds the names
        write("agribalyse-catalogue-4.0", {"flows": flow_rows, "parameters": parameter_rows})
        print(f"{len(reference_40['foods']):,} foods, {len(flow_rows):,} flows, "
              f"{len(parameter_rows):,} parameters of AGRIBALYSE 4.0")
        sys.exit(0)
    if sys.argv[1:]:
        sys.exit("usage: build_catalogue.py [--release 4.0]")
    flow_rows, parameter_rows = foreground_labels()
    food_rows, reference = published_foods()
    catalogue = {"foods": food_rows, "flows": flow_rows, "parameters": parameter_rows}
    for name, data in [("agribalyse-catalogue", catalogue), ("ademe-reference", reference)]:
        write(name, data)
    print(", ".join(f"{len(rows):,} {name}" for name, rows in catalogue.items()))
