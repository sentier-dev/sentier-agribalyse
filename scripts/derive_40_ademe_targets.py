"""Derive ADEME's exact ecoinvent 3.11 technosphere targets from the
licensed AGB 4.0 W/EI export (``source/AGB40_W_EI.CSV``).

Every background reference in the W/EI export exists as a ``Copied from
Ecoinvent`` process block whose Comment records the dataset's *original*
ecoinvent 3.11 name (before SimaPro renaming/elision) and its activity/
product UUIDs. That is ground truth for the mapping the WO-EI pipeline
has to reconstruct by name.

This script resolves each block's original name against
``registry/ecoinvent_catalog.parquet`` and emits a randonneur ``replace``
datapackage covering ONLY the gap set — blocks whose referenced (elided)
name cannot be resolved to a unique 3.11 activity by the matcher's own
recombination logic. The matcher applies it as optional pass 5b
(``Paths.ademe_technosphere_targets_json``).

The output embeds ecoinvent activity nomenclature and derives from
Licensed Data: it is **gitignored** — licensed users regenerate it from
their own W/EI copy, exactly like the ecoinvent snapshots.

Wrong-geography list (EVEA, 2026-11-26). 49 copies carry, under their
name, the inventory of another geography (``Biowaste {RoW}`` holds the {IN}
market): in ecoinvent's 3.9.1 -> 3.10 -> 3.11 correspondence files a dataset
with a new geography has two lines and EVEA's workflow took the wrong one.
ADEME's published results use that content, and EVEA asked that the
without-ecoinvent database link these names to the dataset the library
really holds. When EVEA's workbook is present
(``Paths.evea_wrong_geography_xlsx``, sheet ``Wrong geo``), every listed
copy gets ``"forced": true`` entries, which ``ForcedTargetsTransform``
applies before any name-based step. The target is the dataset EVEA names in column E.
It is cross-checked against the copy itself: the ``Original name`` comment
of such a block repeats the WRONG name, but its ``Process name`` field is
the real identity (``market for biowaste IN``); a listed copy whose process
name is not the dataset EVEA names is reported and left alone.

Usage:  .venv/bin/python scripts/derive_40_ademe_targets.py
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from config.settings import Settings

SP_RE = re.compile(r"^(?P<refprod>[^{|]+)\{(?P<loc>[^}]+)\}\s*\|\s*(?P<act>[^|]+?)\s*\|\s*Cut-off")
ORIG_RE = re.compile(r"Original name from ecoinvent [0-9.]+:\s*(.+)")
NAME_END_RE = re.compile(r"^(.*?\|\s*Cut-off, [SU])")
SECTION_HEADS = {
    "Category type",
    "Process identifier",
    "Type",
    "Process name",
    "Status",
    "Time period",
    "Geography",
    "Technology",
    "Representativeness",
    "Multiple output allocation",
    "Substitution allocation",
    "Cut off rules",
    "Capital goods",
    "Boundary with nature",
    "Infrastructure",
    "Date",
    "Record",
    "Generator",
    "External documents",
    "Literature references",
    "Collection method",
    "Data treatment",
    "Verification",
    "Comment",
    "Allocation rules",
    "System description",
    "Products",
    "Waste treatment",
    "Avoided products",
    "Resources",
    "Materials/fuels",
    "Electricity/heat",
    "Emissions to air",
    "Emissions to water",
    "Emissions to soil",
    "Final waste flows",
    "Non material emissions",
    "Social issues",
    "Economic issues",
    "Waste to treatment",
    "Input parameters",
    "Calculated parameters",
    "End",
}

LOC_FIXES = {"ROW": "RoW", "RER W/O CH": "RER w/o CH", "RER W/O RU": "RER w/o RU"}


EXTRACT_RE = re.compile(r"^Combustion\b[^(]*\(\s*from data\s*:", re.IGNORECASE)


def parse_sp(name: str) -> tuple[str, str, str] | None:
    m = SP_RE.match(name or "")
    if m is None:
        return None
    loc = m.group("loc").strip()
    loc = LOC_FIXES.get(loc.upper(), loc)
    return (
        m.group("refprod").strip().lower().rstrip(", "),
        loc,
        m.group("act").strip().lower(),
    )


def scan_copied_blocks(path: Path) -> list[dict]:
    """Stream the W/EI CSV; return {'sp_name', 'original_name'} per
    'Copied from Ecoinvent' process block."""
    rows: list[dict] = []
    in_process = False
    section = None
    block: dict = {}

    def flush(b: dict) -> None:
        prods = b.get("products", [])
        if not prods or "Copied from Ecoinvent" not in prods[0]:
            return
        m = ORIG_RE.search(b.get("comment", ""))
        if m is None:
            return
        m_end = NAME_END_RE.match(m.group(1).strip())
        if m_end is None:
            return
        rows.append(
            {
                "sp_name": prods[0],
                "original_name": m_end.group(1),
                "process_name": b.get("process_name", ""),
            }
        )

    with open(path, encoding="latin-1") as fh:
        for raw in fh:
            line = raw.rstrip("\n").rstrip("\r")
            if line == "Process":
                in_process, section, block = True, None, {}
                continue
            if not in_process:
                continue
            if line == "End":
                flush(block)
                in_process = False
                continue
            if line in SECTION_HEADS:
                section = line
                continue
            if not line:
                continue
            if section == "Process name":
                block.setdefault("process_name", line.strip())
            elif section == "Comment":
                block["comment"] = block.get("comment", "") + line
            elif section in ("Products", "Waste treatment"):
                block.setdefault("products", []).append(line.split(";")[0])
    return rows


def source_name_variants(sp_name: str, original_name: str) -> list[str]:
    """Every name form under which the WO-EI pipeline may hold this edge:
    the W referenced form, the WO stub forms (suffix variants), the
    suffix-free forms, and the restored full original forms."""
    base = re.sub(r"\s*-\s*Copied from Ecoinvent(?:\s+[SU])?\s*$", "", sp_name).strip()
    orig = original_name.strip()
    variants: set[str] = set()
    for stem in {base, orig}:
        for marker in ("U", "S"):
            swapped = re.sub(r"Cut-off, [SU]$", f"Cut-off, {marker}", stem)
            variants.add(swapped)
            variants.add(f"{swapped} - Adapted from Ecoinvent U")
            variants.add(f"{swapped} - Copied from Ecoinvent U")
    variants.add(sp_name.strip())
    return sorted(variants)


WRONG_GEO_SHEET = "Wrong geo"
WRONG_GEO_NAME_COL, WRONG_GEO_HOLDS_COL = 1, 4  # columns B and E
_MARKER_RE = re.compile(r"Cut-off, [SU]$")


def read_wrong_geography(xlsx: Path) -> dict[str, str]:
    """EVEA's list: copied LCI name -> SimaPro name of the 3.11 dataset its
    inventory really comes from."""
    import openpyxl

    book = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    if WRONG_GEO_SHEET not in book.sheetnames:
        raise ValueError(f"{xlsx} has no {WRONG_GEO_SHEET!r} sheet")
    listed: dict[str, str] = {}
    for row in book[WRONG_GEO_SHEET].iter_rows(values_only=True):
        if len(row) <= WRONG_GEO_HOLDS_COL:
            continue
        name, holds = row[WRONG_GEO_NAME_COL], row[WRONG_GEO_HOLDS_COL]
        if name and "Copied from Ecoinvent" in str(name) and holds:
            listed[str(name).strip()] = str(holds).strip()
    return listed


def _marker_variants(name: str) -> set[str]:
    return {_MARKER_RE.sub(f"Cut-off, {marker}", name) for marker in ("U", "S")}


def geography_entries(
    listed: dict[str, str],
    blocks: list[dict],
    by_full: dict[tuple, list],
    wo_names: dict[str, str],
) -> tuple[list[dict], dict]:
    """Forced ``replace`` entries for EVEA's wrong-geography copies.

    ``listed`` maps each copy to the dataset EVEA says it holds, ``blocks``
    are the copied blocks of the W/EI export (``sp_name``, ``original_name``,
    ``process_name``), ``by_full`` the ecoinvent catalog keyed by (reference
    product, location, activity), ``wo_names`` the name each copy carries in
    the export without ecoinvent. A copy is skipped, and reported, when
    EVEA's dataset does not resolve to one 3.11 activity, when the copy's own
    process name is another dataset, or when a name it would be rewritten
    from is shared with a copy that is NOT on the list.
    """
    by_sp = {b["sp_name"].strip(): b for b in blocks}
    owners: dict[str, set[str]] = defaultdict(set)
    for sp_name, wo_name in wo_names.items():
        for variant in _marker_variants(wo_name):
            owners[variant].add(sp_name.strip())
    entries: list[dict] = []
    seen: set[str] = set()
    report: dict[str, list] = {
        "forced": [],
        "not_in_export": [],
        "unresolved": [],
        "identity_mismatch": [],
        "shared_names_skipped": [],
    }
    for sp_name in sorted(listed):
        block = by_sp.get(sp_name)
        if block is None:
            report["not_in_export"].append(sp_name)
            continue
        key = parse_sp(listed[sp_name])
        hits = by_full.get(key, []) if key is not None else []
        if len(hits) != 1:
            report["unresolved"].append(f"{sp_name}: {listed[sp_name]}")
            continue
        target = hits[0]
        identity = f"{target.name} {target.location}"
        if block.get("process_name", "").strip().lower() != identity.lower():
            report["identity_mismatch"].append(
                f"{sp_name}: EVEA lists '{identity}', the copy is '{block.get('process_name', '')}'"
            )
            continue
        names = set(source_name_variants(sp_name, block["original_name"]))
        if sp_name in wo_names:
            names |= _marker_variants(wo_names[sp_name])
        for src in sorted(names):
            if owners.get(src, set()) - set(listed):
                report["shared_names_skipped"].append(src)
                continue
            if src in seen:
                continue
            seen.add(src)
            entries.append(
                {
                    "source": {"name": src},
                    "target": {
                        "name": str(target.name),
                        "reference product": str(target.reference_product),
                        "location": str(target.location),
                    },
                    "forced": True,
                }
            )
        report["forced"].append(sp_name)
    return entries, report


def _wo_names(paths) -> dict[str, str]:
    """Copied name -> name in the export without ecoinvent (local name map of
    ``derive_40_wo_from_w_ei.py``); empty when the map was never built."""
    path = paths.source / "agribalyse-4.0-evea-copied-to-library-names.json"
    if not path.exists():
        return {}
    return dict(json.loads(path.read_text(encoding="utf-8")).get("entries", {}))


def main() -> int:
    paths = Settings().paths
    w_ei = paths.agb40_w_ei_csv
    if not w_ei.exists():
        raise FileNotFoundError(
            f"{w_ei} not found. This derivation needs ADEME's licensed AGB 4.0 "
            f"export WITH ecoinvent (W/EI). Place it at that path (gitignored)."
        )

    cat = pd.read_parquet(paths.registry_ecoinvent_catalog)
    by_full: dict[tuple, list] = defaultdict(list)
    for r in cat.itertuples():
        key = (
            str(r.reference_product).strip().lower(),
            str(r.location),
            str(r.name).strip().lower(),
        )
        by_full[key].append(r)

    blocks = scan_copied_blocks(w_ei)
    entries: list[dict] = []
    seen_sources: set[str] = set()
    n_agree = n_gap = n_unresolved = 0
    unresolved: list[str] = []

    # bare original activity names, only when unique across the surface
    act_counts: dict[str, int] = defaultdict(int)
    parsed_blocks = []
    for b in blocks:
        po = parse_sp(b["original_name"])
        parsed_blocks.append((b, po))
        if po is not None:
            act_counts[po[2]] += 1

    for b, po in parsed_blocks:
        if po is None:
            n_unresolved += 1
            unresolved.append(b["sp_name"])
            continue
        hits = by_full.get(po, [])
        if len(hits) != 1:
            n_unresolved += 1
            unresolved.append(b["original_name"])
            continue
        target = hits[0]
        # gap test: does the matcher's own elision recombination already
        # resolve the referenced name to this same unique activity?
        pe = parse_sp(b["sp_name"])
        resolved_by_name = False
        if pe is not None:
            for act in (pe[2], f"{pe[2]} {pe[0]}", f"{pe[0]} {pe[2]}"):
                cand = by_full.get((pe[0], pe[1], act), [])
                if len(cand) == 1:
                    resolved_by_name = True
                    break
        if resolved_by_name:
            n_agree += 1
            continue
        n_gap += 1
        names = source_name_variants(b["sp_name"], b["original_name"])
        if act_counts.get(po[2], 0) == 1:
            names.append(str(target.name))
        for src in names:
            if src in seen_sources or EXTRACT_RE.match(src):
                # An extract of a dataset ("Combustion diesel (from data: ...)")
                # is not that dataset: no target for its name.
                continue
            seen_sources.add(src)
            entries.append(
                {
                    "source": {"name": src},
                    "target": {
                        "name": str(target.name),
                        "reference product": str(target.reference_product),
                        "location": str(target.location),
                    },
                }
            )

    geo_report: dict[str, list] = {}
    geo_xlsx = paths.evea_wrong_geography_xlsx
    if geo_xlsx.exists():
        geo_entries, geo_report = geography_entries(
            read_wrong_geography(geo_xlsx), blocks, by_full, _wo_names(paths)
        )
        entries.extend(geo_entries)

    out = paths.ademe_technosphere_targets_json
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "name": "agribalyse-4.0-ademe-technosphere-targets",
                "description": (
                    "ecoinvent 3.11 activity (name, reference product, location) "
                    "behind each SimaPro name AGRIBALYSE 4.0 uses for a background "
                    "dataset, where the name alone does not identify it. Entries "
                    "marked 'forced' are the datasets EVEA's library holds under "
                    "another geography's name (EVEA list of 2026-11-26). Names "
                    "only: no exchange, no amount, no dataset documentation."
                ),
                "source": "ADEME / EVEA AGRIBALYSE 4.0 SimaPro library (names only)",
                "created": date.today().isoformat(),
                "licenses": [
                    {
                        "name": "CC-BY-4.0",
                        "title": "Creative Commons Attribution 4.0 International",
                        "path": "https://creativecommons.org/licenses/by/4.0/legalcode",
                    }
                ],
                "version": "1.0.0",
                "contributors": [],
                "replace": entries,
            },
            indent=1,
            sort_keys=True,
        )
    )
    report = {
        "copied_blocks": len(blocks),
        "agree_by_name": n_agree,
        "gap_targets": n_gap,
        "unresolved_in_311": n_unresolved,
        "replace_entries": len(entries),
        "wrong_geography": {k: len(v) for k, v in geo_report.items()} or None,
        "out": str(out),
    }
    print(json.dumps(report, indent=1))
    for key in ("not_in_export", "unresolved", "identity_mismatch", "shared_names_skipped"):
        for item in geo_report.get(key, []):
            print(f"wrong geography, {key}: {item[:150]}")
    if unresolved:
        print("\nunresolved (legacy/renamed in 3.11 - need manual successors or stay dropped):")
        for u in sorted(set(unresolved)):
            print("  ", u[:110])
    return 0


if __name__ == "__main__":
    sys.exit(main())
