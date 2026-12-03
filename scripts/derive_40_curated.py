"""Derive the 4.0 tier-10/11 artifacts from the committed 3.2 originals.

Both artifacts are *name-synonym* tables (AGB flow name → biosphere
flow name; the matcher resolves the concrete database/compartment at
match time), so they are dataset-version-agnostic and port verbatim —
unlike the UUID-pinned flowmap, no validity gate is needed. We still
report how many target names resolve against the current biosphere
catalog so silent rot shows up in the derivation log.

* ``curated_overrides.json`` → ``agribalyse-4.0-curated-overrides.json``
  (tier 11, CURATED_SYNONYM_FALLBACK)
* ``agribalyse-3.2-biosphere-residuals-llm-reviewed.xlsx`` →
  ``agribalyse-4.0-biosphere-residuals-llm-reviewed.xlsx`` (tier 10,
  LLM_OVERRIDES, byte-identical copy)

Both tiers stay gated behind ``--no-llm`` semantics: run ``dds-link-all``
WITHOUT ``--no-llm`` to apply them.
"""

import json
import shutil
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SRC_CURATED = ROOT / "source" / "curated_overrides.json"
OUT_CURATED = ROOT / "source" / "agribalyse-4.0-curated-overrides.json"
SRC_CONVERSIONS = ROOT / "source" / "agribalyse-3.2-extra-unit-conversions.json"
OUT_CONVERSIONS = ROOT / "source" / "agribalyse-4.0-extra-unit-conversions.json"
SRC_XLSX = ROOT / "source" / "agribalyse-3.2-biosphere-residuals-llm-reviewed.xlsx"
OUT_XLSX = ROOT / "source" / "agribalyse-4.0-biosphere-residuals-llm-reviewed.xlsx"
CATALOG = ROOT / "registry" / "biosphere_catalog.parquet"

catalog_names = set(pd.read_parquet(CATALOG)["name"].astype(str).str.strip().str.lower())


def resolvable(names: list[str]) -> int:
    return sum(1 for n in names if n.strip().lower() in catalog_names)


curated = json.loads(SRC_CURATED.read_text())
# Ratchet: keep the AGB 4.0 review entries (scripts/review_40_residuals.py)
# appended to a previous derivation — re-porting from 3.2 must not drop them.
if OUT_CURATED.exists():
    review_entries = [
        e
        for e in json.loads(OUT_CURATED.read_text()).get("entries", [])
        if str(e.get("notes", "")).startswith("AGB 4.0 review:")
    ]
    curated["entries"] = list(curated.get("entries", [])) + review_entries
    if review_entries:
        print(f"ratchet: carried {len(review_entries)} AGB 4.0 review entries forward")
curated["name"] = "agribalyse-4.0-curated-biosphere-synonyms"
curated["description"] = (
    "Hand-curated AGB -> biosphere synonym fallback for AGRIBALYSE 4.0, "
    f"ported verbatim from the 3.2 table ({SRC_CURATED.name}) - entries are "
    "name-based and bucket-agnostic, so they carry across dataset versions. "
    + curated.get("description", "")
)
OUT_CURATED.write_text(json.dumps(curated, indent=1, sort_keys=True))
targets = [e.get("target_name", "") for e in curated.get("entries", [])]
print(
    f"curated overrides: {len(targets)} entries, "
    f"{resolvable(targets)} target names resolve in the current catalog"
)

conv = json.loads(SRC_CONVERSIONS.read_text())
conv["name"] = "agribalyse-4.0-extra-unit-conversions"
OUT_CONVERSIONS.write_text(json.dumps(conv, indent=2))
print(
    f"extra unit conversions: ported {len(conv.get('entries', []))} entries verbatim "
    f"(unit vocabulary is dataset-agnostic; includes the m3=Sm3 equivalence and the "
    f"inverted time-unit fixes documented against the 21x CC over-estimate)"
)

shutil.copyfile(SRC_XLSX, OUT_XLSX)
reviewed = pd.read_excel(SRC_XLSX)
accepted = reviewed[reviewed.get("decision", "") == "accept"]
print(
    f"llm-reviewed: copied {len(reviewed)} rows ({len(accepted)} accepted), "
    f"{resolvable(list(accepted.get('target_name', pd.Series(dtype=str)).astype(str)))} "
    f"accepted target names resolve in the current catalog"
)
