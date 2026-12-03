"""Derive the delete-aggregated-ecoinvent artifacts for AGB 4.0.

The WO-ecoinvent 4.0 export ships every referenced ecoinvent activity as
an embedded stub ("… | Cut-off, U - Adapted from Ecoinvent …"). Two
kinds hide behind that marker:

* **empty shells** (no non-production exchanges) — plug-in points for
  the licensed background. Left in place, AGB edges link to them
  internally and the real ecoinvent-3.11 supply chain never engages —
  the observed symptom was background-driven methods scoring ~0.
  These are deleted so the technosphere matcher relinks the edges
  against the ecoinvent catalog, exactly as the 3.2 artifacts did for
  the embedded "Copied from Ecoinvent" system processes.
* **content-bearing adaptations** — EVEA modified these deliberately
  (FR tap water market, waste-treatment chains, legacy ecoinvent-2-era
  disposal processes). They are KEPT: many have no 3.11 namesake at
  all (``market for tap water`` has no FR location in 3.11), so
  deleting them stranded 13k consumer edges, which ``drop_unlinked``
  then silently removed from the matrix — biasing every waste / tap
  water / refrigerated-transport-driven score low.

Bio-only aggregates (zero technosphere, ≥1 biosphere) never make the
list either — the runtime ``AggregateDeleter`` safeguard kept those
anyway; deriving them out keeps artifact and runtime consistent.

Product names are only emitted when EVERY marker-matching producer of
that name is deleted — a name shared with a kept producer must survive
or the kept process becomes an orphan that ``DanglingEdgePruner``
strips.

Data-driven: reads the parsed CSV (importer cache) and emits the two
JSONs in the randonneur envelope the ``AgbDeleteAggregatedSource``
ingester expects. Deterministic; rerunnable.
"""

import json
import pickle
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "cache" / "importer_cache.pkl"
SRC_32_PROCESSES = ROOT / "source" / "agribalyse-3.2-delete-aggregated-ecoinvent-processes.json"
OUT_PROCESSES = ROOT / "source" / "agribalyse-4.0-delete-aggregated-ecoinvent-processes.json"
OUT_PRODUCTS = ROOT / "source" / "agribalyse-4.0-delete-aggregated-ecoinvent-products.json"

# The ecoinvent-copy marker in AGB product/process names: a SimaPro
# library reference ("| Cut-off, U" / "| Cut-off, S"), optionally with
# the 4.0 "- Adapted from Ecoinvent" / 3.2 "- Copied from Ecoinvent"
# provenance note.
ECOINVENT_COPY_RE = re.compile(r"\|\s*Cut-?off, [SU]\b")


def _base_name(name: str) -> str:
    """SimaPro name without its ``| Cut-off, S/U …`` system-model tail, so a
    process's own reference flow and its S-copy compare equal."""
    return re.sub(r"\s*\|\s*Cut-?off, [SU]\b.*$", "", name).strip()


def select_deletions(sp_data: list[dict]) -> tuple[list[dict], list[dict], dict[str, int]]:
    """Select empty-shell stub processes (and their now-orphaned products).

    Returns ``(process_entries, product_entries, stats)`` where the
    entries carry the randonneur ``{"source": {...}}`` shape the
    ingester expects.
    """
    process_entries: list[dict] = []
    deleted_product_names: set[str] = set()
    kept_product_names: set[str] = set()
    stats = {"empty_shells": 0, "content_kept": 0, "bio_only_kept": 0}

    for ds in sp_data:
        if ds.get("type") == "product":
            continue
        products = [
            str(exc.get("name", ""))
            for exc in ds.get("exchanges", ())
            if exc.get("type") == "production"
        ]
        if not products or not all(ECOINVENT_COPY_RE.search(p) for p in products):
            continue
        # "Content" excludes the process's own reference flow: SimaPro
        # encodes waste-treatment functional units BACKWARDS as
        # ``technosphere, functional=True`` rows (the waste being treated),
        # so a stub whose only non-production exchange is that reference
        # row is still an EMPTY SHELL. Left in place, the functional
        # promoter turns it into a zero-burden producer that silently
        # swallows every consumer's waste-treatment demand (the vs-EVEA
        # systematic under-estimate; artichoke cc_bio -96%).
        own_names = {
            _base_name(str(exc.get("name", "")))
            for exc in ds.get("exchanges", ())
            if (exc.get("type") == "production" and exc.get("functional") is not False)
            or (exc.get("type") == "technosphere" and exc.get("functional") is True)
        }
        content = [
            exc
            for exc in ds.get("exchanges", ())
            if (
                exc.get("type") != "production"
                and not (exc.get("type") == "technosphere" and exc.get("functional") is True)
            )
            # SimaPro 'Waste to treatment' rows parse as ``production,
            # functional=False``. A non-zero row pointing at a DIFFERENT
            # dataset is real content (ADEME's ``Disposal, X {FR}`` mixes:
            # 0.51 kg incineration + 0.49 kg landfill). A zero row, or the
            # S-copy of the process's own reference flow, is not.
            or (
                exc.get("type") == "production"
                and exc.get("functional") is False
                and bool(exc.get("amount"))
                and _base_name(str(exc.get("name", ""))) not in own_names
            )
        ]
        n_tech = sum(1 for exc in content if exc.get("type") in ("technosphere", "production"))
        n_bio = sum(1 for exc in content if exc.get("type") == "biosphere")
        if not content:
            stats["empty_shells"] += 1
            process_entries.append(
                {
                    "source": {
                        "identifier": str(ds.get("code", "")),
                        "name": str(ds.get("name", "")),
                    }
                }
            )
            deleted_product_names.update(products)
        else:
            stats["bio_only_kept" if (n_tech == 0 and n_bio > 0) else "content_kept"] += 1
            # Only FUNCTIONAL reference flows protect a product name:
            # ``production, functional=False`` rows are SimaPro's
            # generator-side waste-to-treatment references (consumptions,
            # not co-products) and must not keep a stub product alive.
            kept_product_names.update(
                str(exc.get("name", ""))
                for exc in ds.get("exchanges", ())
                if (exc.get("type") == "production" and exc.get("functional") is not False)
                or (exc.get("type") == "technosphere" and exc.get("functional") is True)
            )

    process_entries.sort(key=lambda e: (e["source"]["name"], e["source"]["identifier"]))
    product_entries = [
        {"source": {"name": n}} for n in sorted(deleted_product_names - kept_product_names)
    ]
    return process_entries, product_entries, stats


def emit(path: Path, envelope: dict, name: str, kind: str, entries: list[dict]) -> None:
    payload = dict(envelope)
    payload.update(
        {
            "name": name,
            "description": (
                f"AGB 4.0 embedded ecoinvent {kind} stubs ('Cut-off, S/U … from "
                f"Ecoinvent') with no non-production exchanges, derived from the "
                f"parsed WO-EI export by scripts/derive_40_deletions.py. Deleting "
                f"them forces the technosphere matcher to relink against "
                f"ecoinvent-3.11-cutoff; EVEA's content-bearing adaptations are "
                f"kept in the graph."
            ),
            "delete": entries,
        }
    )
    path.write_text(json.dumps(payload, indent=1, sort_keys=True))
    print(f"wrote {path.name}: {len(entries)} entries")


def main() -> None:
    sp = pickle.loads(CACHE.read_bytes())
    process_entries, product_entries, stats = select_deletions(sp.data)
    envelope = {k: v for k, v in json.loads(SRC_32_PROCESSES.read_text()).items() if k != "delete"}
    emit(
        OUT_PROCESSES,
        envelope,
        "agribalyse-4.0-delete-aggregated-ecoinvent-processes",
        "process",
        process_entries,
    )
    emit(
        OUT_PRODUCTS,
        envelope,
        "agribalyse-4.0-delete-aggregated-ecoinvent-products",
        "product",
        product_entries,
    )
    print(
        f"empty shells deleted: {stats['empty_shells']}; kept content-bearing: "
        f"{stats['content_kept']}; kept bio-only aggregates: {stats['bio_only_kept']}"
    )


if __name__ == "__main__":
    main()
