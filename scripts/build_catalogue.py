"""Refresh the public browse index of AGRIBALYSE 4.0 from ADEME's food table and foreground metadata.

    uv run --with pandas --with pyarrow python -I scripts/build_catalogue.py

The release gives the foods, their results, and the names of the flows and parameters of its
foreground inventory. The names are read from ADEME's export as the repository ships it, without
the ecoinvent datasets it carried: names, compartments and units only, never an amount or a
parameter value. AGRIBALYSE 4.0's public release holds no inventory, so the foods and results are
read from the committed copy of the sheet "Synthese 4.0" (scripts/agribalyse_release.py synthese)
and written to site/assets/ademe-reference-4.0.json; the names go to
site/assets/agribalyse-catalogue-4.0.json.
"""

import csv
import hashlib
import json
import lzma
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECTIONS = re.compile(
    r"^(Resources|Emissions to air|Emissions to water|Emissions to soil|Input parameters|Calculated parameters)\n"
    r"((?:[^\n]+\n)+)", re.MULTILINE
)


# Stable indicator IDs shared with the step explorer, in the order of ADEME's results.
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


# ADEME's export as the repository ships it; it must have the checksum its manifest records.
EXPORTS = {
    "4.0": "source/AGB40_ecoinvent_free.CSV.xz",
}


def recorded_checksum(release):
    manifest = json.loads((ROOT / f"source/agribalyse-{release}-stripped-ecoinvent-processes.json").read_text())
    return manifest["stripped_csv"]["sha256"], "the file its manifest records"


def foreground_labels(release="4.0"):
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
    # --release 4.0 is still accepted; 4.0 is the only release the site shows
    if sys.argv[1:] not in ([], ["--release", "4.0"]):
        sys.exit("usage: build_catalogue.py [--release 4.0]")
    reference_40 = published_foods_40()
    flow_rows, parameter_rows = foreground_labels("4.0")
    write("ademe-reference-4.0", reference_40)
    # the foods of 4.0 are in its reference file already; this file adds the names
    write("agribalyse-catalogue-4.0", {"flows": flow_rows, "parameters": parameter_rows})
    print(f"{len(reference_40['foods']):,} foods, {len(flow_rows):,} flows, "
          f"{len(parameter_rows):,} parameters of AGRIBALYSE 4.0")
