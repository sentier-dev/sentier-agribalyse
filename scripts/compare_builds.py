"""The comparison of AGRIBALYSE 4.0 that the site shows: ADEME's published scores, the first import, the current one.

    python scripts/compare_builds.py --first TREE --current TREE --out chain.json \\
        --public-foods site/assets/food-scores-4.0.json --results-csv food-comparison-4.0.csv

Each TREE is a checkout with its own licensed 4.0 build from the distributable export: it keeps the run report
and the scored Parquet under dashboard/4.0/. Only ADEME's named foods and their impact scores are written. The
sentier-diagnostics package and pandas are needed.
"""

import argparse
import hashlib
import json
import math
import subprocess
from pathlib import Path

import pandas as pd
from sentier_diagnostics import chain
from sentier_diagnostics import matrix as matrix_format

ROOT = Path(__file__).resolve().parents[1]
STATES = [
    ("first", "First import, 3 December", "AGRIBALYSE 4.0 imported from the distributable export the day after its release."),
    ("current", "Current import", "The same export, imported again by the code of the recorded run, with the changes to the "
     "import since 3 December."),
]


def load(tree):
    report = json.loads((tree / "dashboard/4.0/run_report.json").read_text(encoding="utf-8"))
    if report["settings"]["agribalyse_version"] != "4.0" or report["stages"]["csv_source"]["variant"] != "ecoinvent-free":
        raise ValueError(f"{tree} is not a build of AGRIBALYSE 4.0 from the distributable export")
    commit = subprocess.check_output(["git", "-C", str(tree), "rev-parse", "HEAD"], text=True).strip()
    source = json.loads((tree / "source/agribalyse-4.0-stripped-ecoinvent-processes.json").read_text(encoding="utf-8"))
    table = pd.read_parquet(tree / "dashboard/4.0/backtest/scores.parquet")
    table["Code AGB"] = table["Code AGB"].astype(str)
    if not table["Code AGB"].is_unique:
        raise ValueError("Duplicate reference product code")
    return table.set_index("Code AGB").sort_index(), commit, source["stripped_csv"]["sha256"]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for key, _, _ in STATES:
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--public-foods", required=True, type=Path)
    parser.add_argument("--results-csv", type=Path)
    args = parser.parse_args()
    data = {key: load(getattr(args, key)) for key, _, _ in STATES}
    base, _, export = data["first"]
    # The indicators carry the names and the short names of the recorded comparison, and the units
    # of ADEME's 4.0 sheet (the recorded ones came from the 3.2 sheet, which writes "kg CVC11 eq").
    recorded = json.loads((ROOT / "site/licensed-run.json").read_text(encoding="utf-8"))["diagnostics"]["indicators"]
    sheet = json.loads((ROOT / "site/assets/ademe-reference-4.0.json").read_text(encoding="utf-8"))["indicators"]
    units = {i["id"]: i["unit"] for i in sheet}
    if {i["id"] for i in recorded} - set(units):
        raise ValueError("ADEME's 4.0 sheet lacks an indicator of the recorded comparison")
    recorded = [i | {"unit": units[i["id"]]} for i in recorded]
    methods = {c.removeprefix("reference_").capitalize(): c.removeprefix("reference_") for c in base if c.startswith("reference_")}
    indicators = [(i["id"], i["name"], i["short"], i["unit"]) for i in recorded]
    if set(methods) != {name for _, name, _, _ in indicators}:
        raise ValueError("The builds and the recorded comparison name different indicators")

    def numbers(frame, prefix):
        return {key: {code: float(x) if pd.notna(x) and math.isfinite(x) else None for code, x in frame[prefix + methods[name]].items()}
                for key, name, _, _ in indicators}

    values = {"ademe": numbers(base, "reference_")}
    states = [chain.state("ademe", "ADEME reference", kind="published",
                          about="Published impact scores per kilogram of food in AGRIBALYSE 4.0.")]
    steps = []
    for key, label, about in STATES:
        frame, commit, checksum = data[key]
        if checksum != export or not frame.index.equals(base.index) or numbers(frame, "reference_") != values["ademe"]:
            raise ValueError(f"{label}: another export, product table or reference")
        values[key] = numbers(frame, "computed_")
        states.append(chain.state(key, label, about=about, identity={"Adapter revision": commit, "Export SHA-256": export},
                                  join={"compared": int(frame.mapped.sum()), "unmatched": int((~frame.mapped.astype(bool)).sum())}))
        first = key == "first"
        steps.append(chain.step(key, "Reproduce ADEME’s results" if first else "Changes to the import since 3 December",
                                kind="reproduction" if first else "build change", about=about, explained=False,
                                tolerance=chain.tolerance(0.05 if first else 1e-6, basis="declared",
                                                          note="Review band for agreement with ADEME." if first
                                                          else "Relative tolerance for two computed results.")))
    names = {code: {"name": row["LCI Name"], "group": row["Groupe d'aliment"]} for code, row in base.iterrows()}
    title = "From ADEME’s results to the current import of 4.0"
    options = dict(
        indicators=indicators, states=states, steps=steps, values=values, units={code: "kg of product" for code in base.index},
        item_word=("product", "products"), indicator_word=("indicator", "indicators"),
        about="Compare ADEME’s published scores with the import for each kilogram of food. Choose a food to see its scores and "
              "their units, or select a build step to trace a change.",
        notes=["The diagnostic comparison uses the larger absolute score as the denominator and groups near-zero results. The Score "
               "stage separately tests a 5% difference relative to ADEME for non-zero reference values.",
               "The second step groups several changes. Its results alone cannot attribute a difference to any single one."],
        tier="items", names=names)
    output = chain.build(title, audience="public", listed=len(names), **options)
    # The table holds every food, those that agree with ADEME in every indicator included.
    _, matrix = chain.build_with_matrix(title, audience="local", matrix_file=args.public_foods.name, **options)
    rows = output["items"]
    output["items"] = rows[:24]
    counts = output["items_count"]
    counts.update(listed=len(output["items"]), not_listed=counts["qualifying"] - len(output["items"]))
    errors = matrix_format.errors(matrix) or matrix_format.against(
        matrix, {**output, "matrix": {"file": args.public_foods.name, "items": len(names)}})
    if errors:
        raise ValueError("; ".join(errors[:10]))
    matrix_format.write(matrix, args.public_foods)
    chain.write(output, args.out)
    if args.results_csv:
        table = [[code, food["name"], food["group"], name, unit, values["ademe"][key][code], values["first"][key][code], values["current"][key][code]]
                 for code, food in names.items() for key, name, _, unit in indicators]
        pd.DataFrame(table, columns=["Code AGB", "Food", "Group", "Indicator", "Unit per kg of food", "ADEME published",
                                     "First import", "Current import"]).to_csv(args.results_csv, index=False)
    digest = hashlib.sha256(json.dumps(json.loads(args.out.read_text(encoding="utf-8")), sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    print("chain_sha256", digest)
    print("sha256", hashlib.sha256(args.public_foods.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
