"""The climate totals of two local builds: from the distributable export and from ADEME's full one."""

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "site/assets/source-comparison-4.0.json"
INPUTS = (("Distributable source", "ecoinvent-free"), ("Full licensed source", "full"))
CODE = ("src", "scripts", "pyproject.toml", "uv.lock")
METHODS_SOURCE = re.compile(r"https://github\.com/ecoinvent/lcia/blob/[0-9a-f]{40}/3\.11/methods_mapped/[A-Za-z0-9%._-]+\.csv")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def table_row(label, hits, total):
    if not (type(hits) is int and type(total) is int and 0 <= hits <= total and total > 0):
        raise ValueError("Invalid climate result counts")
    verdict = "Passed" if 100 * hits >= 99 * total else "Missed"
    # Two decimals, so that a share just under the target never prints as the target itself
    # (2,427 of 2,452 is 98.98%, not "99.0%").
    return f"| {label} | {hits:,} of {total:,} ({hits / total:.2%}) | {total - hits:,} | {verdict} |"


def collect(trees, provenance):
    """The climate totals of two local 4.0 builds, and where their characterisation factors came from.

    Reads each build's run report and backtest summary. Only totals, the code revision and the
    methods' public source are kept; the scores by food stay on the machine that ran the builds.
    """
    import pandas as pd  # refreshing only, on that machine; --check needs no pandas

    runs = []
    for (_, variant), tree in zip(INPUTS, trees):
        report = read(tree / "dashboard/4.0/run_report.json")
        if report["settings"]["agribalyse_version"] != "4.0" or report["stages"]["csv_source"]["variant"] != variant:
            raise ValueError(f"{tree} is not the {variant} build of AGRIBALYSE 4.0")
        git = ["git", "-C", str(tree)]
        if subprocess.run([*git, "status", "--porcelain", "--", *CODE], capture_output=True, text=True, check=True).stdout:
            raise ValueError(f"{tree} ran code that is not committed")
        revision = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        row = pd.read_parquet(tree / "dashboard/4.0/backtest/summary.parquet").set_index("method").loc["climate change"]
        runs.append({"input": variant, "date": report["timestamp"][:10], "revision": revision,
                     "compared": int(row["n_compared"]), "within_5pct": int(row["within_5pct"])})
    methods = read(provenance)["lcia_mapping"]
    return {"runs": runs, "methods": {key: methods[key] for key in ("file", "source", "licence", "sha256")}}


def render(snapshot):
    runs, methods = snapshot["runs"], snapshot["methods"]
    if [run["input"] for run in runs] != [variant for _, variant in INPUTS]:
        raise ValueError("Expected the distributable and the full build of 4.0")
    if len({(run["date"], run["revision"], run["compared"]) for run in runs}) != 1:
        raise ValueError("The 4.0 builds differ in date, revision or foods compared")
    if not METHODS_SOURCE.fullmatch(methods["source"]) or not re.fullmatch(r"[0-9a-f]{64}", methods["sha256"]):
        raise ValueError("Unrecognised source of the 4.0 characterisation factors")
    run = runs[0]
    year, month, day = (int(part) for part in run["date"].split("-"))
    total = run["compared"]
    table = "\n".join([
        "| AGRIBALYSE 4.0 input | Foods within 5% of ADEME | Outside tolerance | 99% target |",
        "|---|---|---:|---|",
        *(table_row(label, build["within_5pct"], build["compared"]) for (label, _), build in zip(INPUTS, runs)),
    ])
    note = (f"The 99% target needs {-(-99 * total // 100):,} of the {total:,} foods. "
            f"Both builds ran on {day} {MONTHS[month - 1]} {year}, on revision `{run['revision'][:7]}` and "
            "the ecoinvent 3.11 cut-off release. Their characterisation factors of EF 3.1 came from "
            "ecoinvent's published mapping of EF 3.1 to ecoinvent 3.11, as in the run below, "
            f"[{methods['file']}]({methods['source']}) ({methods['licence']}), not from the methods workbook "
            "that `dds-bootstrap-ecoinvent` downloads with a licence. The two were not compared for 3.11.")
    return [(ROOT / "site/build.md", "source comparison 4.0", f"{table}\n\n{note}")]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-builds", nargs=2, type=Path, metavar=("DISTRIBUTABLE", "FULL"),
                        help="checkouts that ran the two local builds")
    parser.add_argument("--methods-provenance", type=Path,
                        help="record of where those builds' characterisation factors came from")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if (args.from_builds is None) != (args.methods_provenance is None) or (args.from_builds and args.check):
        parser.error("Refreshing needs both builds and the methods record. Use --check separately.")
    snapshot = collect(args.from_builds, args.methods_provenance) if args.from_builds else read(SNAPSHOT)
    for path, name, content in render(snapshot):
        before, start, remaining = path.read_text().partition(f"<!-- {name} -->")
        _, end, after = remaining.partition(f"<!-- end {name} -->")
        if not start or not end:
            raise ValueError(f"Missing {name} marker in {path.name}")
        updated = f"{before}{start}\n\n{content}\n\n{end}{after}"
        if args.check:
            if path.read_text() != updated:
                raise SystemExit(f"Stale {name} in {path.name}")
        else:
            path.write_text(updated)
    if args.from_builds:
        SNAPSHOT.write_text(json.dumps(snapshot, indent=2) + "\n")


if __name__ == "__main__":
    main()
