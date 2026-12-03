"""Derive source/agribalyse-4.0-ecoinvent-biosphere.json from the 3.2 flowmap.

Spec §4 says the correction artifacts are re-derived per release, never
blindly assumed. Two phases:

1. **Port with validity gate** — a 3.2 entry survives only if its target
   UUID exists in the ecoinvent-3.11 biosphere snapshot (checked
   2026-08-18: all 4,039 do — ecoinvent kept biosphere UUIDs stable
   across 3.10 → 3.11).
2. **Region extension (audit-driven)** — AGB 4.0 introduces region codes
   the 3.2 flowmap never saw (GP, IN-state grids, BF/CI/CM/EG, …). For
   every flow in the current unlinked audit whose name parses to
   ``<base>, <region>`` with a recognised region AND whose base already
   has regional entries in the flowmap, clone those entries (every
   context) under the new region's name — same base target UUID; the
   per-region identity survives via the ``@<region>`` synthetic-code
   machinery downstream. Skipped when no unlinked audit exists yet.

3. **SimaPro nomenclature renames** — EVEA's 2026-10-20 export carries
   SimaPro 10.3 substance names (``Water, IAI Area, Western and Central
   Europe``, ``Thiocyanic acid (-1 ion)``, …) while ecoinvent 3.11 keeps the
   old ones. Every entry of an old name in the committed rename table
   (``source/agribalyse-4.0-simapro-substance-renames.json``) is cloned
   under the new name, same target and same ecoinvent location.

Rerunnable and deterministic; re-derive after each link run until the
extension count converges to zero.
"""

import json
import sys
from collections.abc import Mapping
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from matching.regional_suffix import RegionalSuffixParser

SRC_32 = ROOT / "source" / "agribalyse-3.2-ecoinvent-3.10-biosphere.json"
CATALOG = ROOT / "registry" / "biosphere_catalog.parquet"
UNLINKED = ROOT / "unlinked" / "biosphere_unlinked.xlsx"
RENAMES = ROOT / "source" / "agribalyse-4.0-simapro-substance-renames.json"
OUT = ROOT / "source" / "agribalyse-4.0-ecoinvent-biosphere.json"
BIOSPHERE_DB = "ecoinvent-3.11-biosphere"
RENAME_COMMENT = "SimaPro nomenclature rename of"


def describe(*, n_ported: int, n_dropped: int, n_extended: int, n_renamed: int) -> str:
    """Datapackage description; the three kept counts sum to ``len(update)``."""
    return (
        f"Tier-4 biosphere flowmap for AGRIBALYSE 4.0, derived from the 3.2 "
        f"flowmap ({SRC_32.name}): entries kept only when the target UUID "
        f"exists in {BIOSPHERE_DB} ({n_ported} ported, {n_dropped} dropped), "
        f"plus {n_extended} audit-driven region-extension entries for "
        f"AGB-4.0-new region codes and {n_renamed} SimaPro-10.3 nomenclature "
        f"clones ({RENAMES.name})."
    )


def load_renames(path: Path) -> dict[str, str]:
    return dict(json.loads(path.read_text(encoding="utf-8"))["renames"])


def extend_with_renames(entries: list[dict], renames: Mapping[str, str]) -> list[dict]:
    """Clone every entry whose source name is an old SimaPro name under its
    new name (every context), unless the new name already has an entry for
    that context. Inputs are not mutated."""
    present = {
        (str(e["source"].get("name", "")), tuple(e["source"].get("context", ()) or ()))
        for e in entries
    }
    added: list[dict] = []
    for entry in entries:
        old = str(entry["source"].get("name", ""))
        new = renames.get(old)
        if new is None:
            continue
        context = tuple(entry["source"].get("context", ()) or ())
        if (new, context) in present:
            continue
        clone = json.loads(json.dumps(entry))
        clone["source"]["name"] = new
        clone["comment"] = f"{RENAME_COMMENT} '{old}' (SimaPro 10.3, EVEA export 2026-10-20)"
        added.append(clone)
        present.add((new, context))
    return added


def main() -> None:
    flowmap = json.loads(SRC_32.read_text())
    catalog = pd.read_parquet(CATALOG)
    alive = set(catalog.loc[catalog.database == BIOSPHERE_DB, "code"].astype(str))

    kept, dropped = [], []
    for entry in flowmap.get("update", []):
        target_uuid = str(entry.get("target", {}).get("identifier", ""))
        (kept if target_uuid in alive else dropped).append(entry)

    # ---- Phase 2: region extension ------------------------------------------
    parser = RegionalSuffixParser()

    # Group the ported regional entries by base name: every (context, unit,
    # target) combination an existing region carries becomes the template the
    # new region inherits.
    base_templates: dict[str, dict[tuple, dict]] = {}
    for entry in kept:
        src_name = str(entry["source"].get("name", ""))
        base, region = parser.parse(src_name)
        if not region:
            continue
        key = (
            str(entry["source"].get("unit", "")),
            tuple(entry["source"].get("context", ()) or ()),
        )
        base_templates.setdefault(base.lower(), {}).setdefault(key, entry)

    existing = {
        (str(e["source"].get("name", "")).lower(), tuple(e["source"].get("context", ()) or ()))
        for e in kept
    }
    extended = []

    # Ratchet: extensions synthesized in earlier derivations resolved their
    # flows, so those names no longer appear in the current audit — carrying
    # the previous output's extension entries forward keeps the derivation
    # monotone instead of oscillating with the audit.
    if OUT.exists():
        for entry in json.loads(OUT.read_text()).get("update", []):
            if not str(entry.get("comment", "")).startswith("Region extension"):
                continue
            key = (
                str(entry["source"].get("name", "")).lower(),
                tuple(entry["source"].get("context", ()) or ()),
            )
            if key in existing:
                continue
            extended.append(entry)
            existing.add(key)
    if UNLINKED.exists():
        unlinked_names = sorted(set(pd.read_excel(UNLINKED)["source_name"].astype(str)))
        for name in unlinked_names:
            base, region = parser.parse(name)
            if not region:
                continue
            templates = base_templates.get(base.lower())
            if not templates:
                continue
            for (_unit, context), template in sorted(templates.items()):
                if (name.lower(), context) in existing:
                    continue
                clone = json.loads(json.dumps(template))
                clone["comment"] = "Region extension for AGB 4.0 (audit-driven, base template)"
                clone["location"] = region
                clone["source"]["name"] = name
                extended.append(clone)
                existing.add((name.lower(), context))
    else:
        print("no unlinked audit yet — skipping region extension")

    kept.extend(extended)

    # ---- Phase 3: SimaPro nomenclature renames ------------------------------
    renamed = extend_with_renames(kept, load_renames(RENAMES)) if RENAMES.exists() else []
    kept.extend(renamed)
    kept.sort(key=lambda e: (str(e["source"].get("name", "")), str(e["source"].get("context", ""))))
    # Preserve the full randonneur datapackage envelope (contributors, created,
    # licenses, graph_context, mapping, …) — rn.Datapackage.from_json requires
    # it — and override only the identity fields for the 4.0 derivation.
    payload = {k: v for k, v in flowmap.items() if k != "update"}
    payload.update(
        {
            "name": "agribalyse-4.0-ecoinvent-biosphere",
            "description": describe(
                n_ported=len(kept) - len(extended) - len(renamed),
                n_dropped=len(dropped),
                n_extended=len(extended),
                n_renamed=len(renamed),
            ),
            "source_id": "SimaPro-10",
            "target_id": BIOSPHERE_DB,
            "update": kept,
        }
    )
    OUT.write_text(json.dumps(payload, indent=1, sort_keys=True))
    print(f"wrote {OUT}")
    print(
        f"ported {len(kept) - len(extended) - len(renamed)}, dropped {len(dropped)}, "
        f"region-extended {len(extended)}, renamed {len(renamed)}"
    )


if __name__ == "__main__":
    main()
