"""AGB 4.0 residual review — append decisions to the curated overrides.

Reviews the 36 genuinely-unmatched flows left after the mechanical
derivations (flowmap port + region extension + 3.2 curated tiers),
2026-08-18 audit. Each ACCEPT maps an AGB name to a verified catalog
name (tier 11, bucket-agnostic, matcher resolves db/compartment); each
PIN is a deliberate CURATED_TARGETED cross-compartment entry with its
full target; each REJECT documents why no defensible target exists
(``is_unmatchable``).

Self-validating: every accept target is checked against the built
biosphere catalog (exact case-insensitive name) and the script fails if
one stops resolving. Idempotent: entries are keyed by source_name and
re-runs replace the previous review block (notes prefixed 'AGB 4.0
review:').
"""

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CURATED = ROOT / "source" / "agribalyse-4.0-curated-overrides.json"
CATALOG = ROOT / "registry" / "biosphere_catalog.parquet"
NOTE_PREFIX = "AGB 4.0 review:"

# (source_name, target_name, note) — target verified in catalog.
ACCEPTS: list[tuple[str, str, str]] = [
    (
        "3-Methyl-n-{2-methyl-1-[2-methyl-4-(propan-2-yloxy)phenyl]-1-oxopropan-2-yl}thiophene-2-carboxamide",
        "3-methyl-n-{2-methyl-1-[2-methyl-4-(propan-2-yloxy)phenyl]-1-oxopropan-2-yl}thiophene-2-carboxamide",
        "new 4.0 pesticide; exact EF flow (case difference only)",
    ),
    (
        "5-Chloro-2-methoxy-4-methyl-3-(2,3,4-trimethoxy-6-methylbenzoyl)pyridine",
        "5-chloro-2-methoxy-4-methyl-3-(2,3,4-trimethoxy-6-methylbenzoyl)pyridine",
        "new 4.0 pesticide; exact EF flow (case difference only)",
    ),
    (
        "Methyl-3-(4-chlorophenyl)-3-((n-(isopropylcarbonyl)-l-valyl)amino)propanoate",
        "methyl-3-(4-chlorophenyl)-3-((n-(isopropylcarbonyl)-l-valyl)amino)propanoate",
        "new 4.0 pesticide; exact EF flow (case difference only)",
    ),
    (
        "N-[2-(3,4-Dichlorophenyl)-4-fluorophenyl]-3-(difluoromethyl)-1-methyl-1h-pyrazole-4-carboxamide",
        "n-[2-(3,4-dichlorophenyl)-4-fluorophenyl]-3-(difluoromethyl)-1-methyl-1h-pyrazole-4-carboxamide",
        "new 4.0 pesticide; exact EF flow (case difference only)",
    ),
    (
        "S-allyl 5-amino-2,3-dihydro-2-isopropyl-3-oxo-4-(o-tolyl)pyrazole-1-carbothioate",
        "s-allyl 5-amino-2,3-dihydro-2-isopropyl-3-oxo-4-(o-tolyl)pyrazole-1-carbothioate",
        "new 4.0 pesticide; exact EF flow (case difference only)",
    ),
    (
        "Butylcarbamate, iodopropynyl",
        "Butylcarbamate, iodopropynyl",
        "exact biosphere3 flow; pin past earlier-tier miss",
    ),
    ("Calcium (II)", "Calcium II", "ecoinvent 3.10+ ion naming; parentheses difference only"),
    ("Sodium (I)", "Sodium I", "ecoinvent 3.10+ ion naming; parentheses difference only"),
    (
        "Carbon, organic, decrease in soil or biomass stock",
        "Carbon, organic, decrease in soil or biomass stock",
        "exact ecoinvent-3.11-biosphere flow, same compartment",
    ),
    (
        "Gas, mine, off-gas, process, coal mining",
        "Gas, mine, off-gas, process, coal mining",
        "exact flow in biosphere3 + ecoinvent biosphere; pin past cross-db ambiguity skip",
    ),
    (
        "Gas, mine, off-gas, process, coal mining, 36 MJ per m3",
        "Gas, mine, off-gas, process, coal mining",
        "legacy energy-content alias of the base flow (m3-to-m3)",
    ),
    (
        "Gas, natural, 35 MJ per m3",
        "Gas, natural",
        "legacy energy-content alias of the base flow (m3-to-m3)",
    ),
    (
        "Gas, natural, 36 MJ per m3",
        "Gas, natural",
        "legacy energy-content alias of the base flow (m3-to-m3)",
    ),
    (
        "Gas, natural, 36.6 MJ per m3",
        "Gas, natural",
        "legacy energy-content alias of the base flow (m3-to-m3)",
    ),
    (
        "Oil, crude, 43.4 MJ per kg",
        "Oil, crude",
        "legacy energy-content alias of the base flow (kg-to-kg)",
    ),
    (
        "Phenylisocyanate",
        "Phenyl isocyanate",
        "spacing variant; exact ecoinvent-3.11-biosphere flow, water compartment",
    ),
    (
        "BOD5 (Biological Oxygen Demand), BF",
        "BOD5, Biological Oxygen Demand",
        "regional (BF) spelled-out variant of the standard indicator flow",
    ),
    (
        "COD (Chemical Oxygen Demand), BF",
        "COD, Chemical Oxygen Demand",
        "regional (BF) spelled-out variant of the standard indicator flow",
    ),
    (
        "Transformation, from forest, intensive, FR",
        "Transformation, from forest, intensive",
        "regional suffix on an exact base flow",
    ),
    (
        "Transformation, to permanent crop, FR",
        "Transformation, to permanent crop",
        "regional suffix on an exact base flow",
    ),
    (
        "Transformation, from grassland/pasture/meadow, FR",
        "Transformation, from grassland, natural, for livestock grazing",
        "pasture/meadow semantics = livestock grazing in the LANCA vocabulary",
    ),
    (
        "Transformation, to grassland/pasture/meadow, FR",
        "Transformation, to grassland, natural, for livestock grazing",
        "pasture/meadow semantics = livestock grazing in the LANCA vocabulary",
    ),
    (
        "Transformation, from urban, green areas",
        "Transformation, from urban, green area",
        "plural/singular variant of an exact flow",
    ),
    (
        "Transformation, from wetland",
        "Transformation, from wetland, inland (non-use)",
        "inland chosen over coastal: French agricultural context; revisit if coastal "
        "aquaculture products regress",
    ),
    (
        "Transformation, from annual crop, fallow",
        "Transformation, from annual crop",
        "fallow subtype absent from the vocabulary; generic parent is the nearest CF",
    ),
    (
        "Occupation, annual crop, fallow",
        "Occupation, annual crop",
        "fallow subtype absent from the vocabulary; generic parent is the nearest CF",
    ),
    # 2026-10-25, EVEA export 2026-10-20 (SimaPro 10.3 nomenclature): the
    # tier-6 randonneur package simapro-9-ecoinvent-3-water-slash-m3 keys the
    # old IAI names; both target 'Water' (air / water, cubic meter) at 1.0.
    (
        "Water/m3, IAI Area, Western and Central Europe",
        "Water",
        "SimaPro 10.3 rename of 'Water/m3, IAI Area, EU27 & EFTA' (tier-6 package keys "
        "the old name); same m3 'Water' target, unregionalised as before",
    ),
    (
        "Water/m3, IAI Area, Russia and Eastern Europe",
        "Water",
        "SimaPro 10.3 rename of 'Water/m3, IAI Area, Russia & RER w/o EU27 & EFTA' "
        "(tier-6 package keys the old name); same m3 'Water' target, unregionalised as before",
    ),
]

# (source_name, source_context, target, note) — deliberate cross-compartment
# pins (commit 622b635, 2026-08-28). The curated direct-hit branch is the one
# mechanism that bypasses the cross-bucket guard; the entry must carry the
# post-normalisation source context and the full target so the flow_id joins
# the method-CF rows. Kept here so a regeneration cannot revert them again
# (it did on 2026-10-25).
PINS: list[tuple[str, list, dict, str]] = [
    (
        "Carbon dioxide, to soil or biomass stock",
        ["air", "non-urban air or from high stacks"],
        {
            "target_name": "Carbon dioxide, to soil or biomass stock",
            "target_code": "375bc95e-6596-4aa1-9716-80ff51b9da77",
            "target_db": "ecoinvent-3.11-biosphere",
            "source_unit": "kilogram",
            "target_unit": "kilogram",
            "unit_conversion": 1.0,
        },
        "AGB files this LULUC stock flow under air, biosphere3/ecoinvent under soil. "
        "Deliberate cross-compartment pin (the curated direct-hit branch is the "
        "sanctioned mechanism): same substance and stock semantics, only the filing "
        "compartment differs, and EF v3.1 characterises the flow identically (CF -1.0 "
        "in climate change + climate change: land use, all soil sub-compartments). "
        "Target is the generic [soil] context UUID; db must be ecoinvent-3.11-biosphere "
        "so the flow_id joins the method-CF rows. Links 1,162 exchanges of negative "
        "climate-LULUC uptake that 3.2 left unlinked (3.1.1 known-unlinked).",
    ),
]

# (source_name, source_context, note)
REJECTS: list[tuple[str, list, str]] = [
    (
        "(Z)-1,3,3,3-Tetrafluoroprop-1-ene",
        ["air"],
        "HFO-1234ze(Z) refrigerant — no flow in biosphere3 / ecoinvent / EF; "
        "near-zero GWP so omission is benign",
    ),
    (
        "Trifluoropropene, HFC-1243zf",
        ["air"],
        "HFO refrigerant — no flow in biosphere3 / ecoinvent / EF; near-zero GWP",
    ),
    (
        "Methane, chlorofluoro-, HCFC-31",
        ["air"],
        "no flow in any registered database (only HCFC-21/-22 exist)",
    ),
    (
        "Carbon black",
        ["air", "non-urban air or from high stacks"],
        "soot emission has no dedicated flow; mapping onto PM flows would "
        "double-count particulate matter",
    ),
    (
        "Ferric phosphate",
        ["air", "non-urban air or from high stacks"],
        "molluscicide — no flow in biosphere3 / ecoinvent / EF",
    ),
    (
        "Net Primary Production (NPP)",
        ["natural resource", "biotic"],
        "biomass accounting flow with no CF concept in EF v3.1",
    ),
    (
        "Net Primary Production (NPP)",
        ["non-material"],
        "biomass accounting flow with no CF concept in EF v3.1 (filed under "
        "'Non material emissions' since the 2026-10-20 export)",
    ),
    (
        "Transformation, from artificial areas",
        ["natural resource", "land"],
        "four urban subtypes are equally plausible targets; an arbitrary pick "
        "would set the land-use CF arbitrarily",
    ),
    (
        "Triazine, 1,3,5-",
        ["air", "non-urban air or from high stacks"],
        "parent compound not in any database (only substituted derivatives)",
    ),
    (
        "Water/m3, RoE",
        ["air"],
        "SimaPro per-m3 alias of Water[air] (kg); unit-mismatched mapping would "
        "need a density conversion the water-CF history shows is error-prone",
    ),
]


def build_entries(existing: list[dict]) -> list[dict]:
    """Replace the previous review block (notes prefixed ``NOTE_PREFIX``) with
    the current ACCEPTS, PINS and REJECTS; everything else passes through."""
    entries = [e for e in existing if not str(e.get("notes", "")).startswith(NOTE_PREFIX)]
    for source_name, target_name, note in ACCEPTS:
        entries.append(
            {
                "source_name": source_name,
                "target_name": target_name,
                "target_db": "",
                "tier": "CURATED_SYNONYM_FALLBACK",
                "unit_conversion": 1.0,
                "notes": f"{NOTE_PREFIX} {note}",
            }
        )
    for source_name, context, target, note in PINS:
        entries.append(
            {
                "source_name": source_name,
                "source_context": context,
                "tier": "CURATED_TARGETED",
                **target,
                "notes": f"{NOTE_PREFIX} {note}",
            }
        )
    for source_name, context, note in REJECTS:
        entries.append(
            {
                "source_name": source_name,
                "source_context": context,
                "is_unmatchable": True,
                "notes": f"{NOTE_PREFIX} {note}",
            }
        )
    return sorted(entries, key=lambda e: str(e.get("source_name", "")).lower())


def main() -> None:
    catalog_names = set(pd.read_parquet(CATALOG)["name"].astype(str).str.strip().str.lower())
    bad = [t for _, t, _ in ACCEPTS if t.strip().lower() not in catalog_names]
    if bad:
        sys.exit(f"accept targets no longer resolve in the catalog: {bad}")
    payload = json.loads(CURATED.read_text())
    payload["entries"] = build_entries(payload["entries"])
    CURATED.write_text(json.dumps(payload, indent=1, sort_keys=True))
    print(
        f"wrote {CURATED}: {len(ACCEPTS)} accepts + {len(PINS)} pins + "
        f"{len(REJECTS)} documented rejections"
    )


if __name__ == "__main__":
    main()
