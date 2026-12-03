"""``TechnosphereMatcher`` — registry-driven, parquet-backed, no SQLite.

Replaces the legacy bw2io ``match_database(ei_db, ...)`` call chain with
direct lookups into ``EcoinventCatalog``. The match passes are:

1. Apply ``ChangeElectricityUnitMjToKwh`` to harmonise electricity units.
2. Strict 4-field match (name, unit, location, reference product).
3. Registry-driven unit conversions for unlinked technosphere edges.
4. Strict 4-field match again (now that units have been harmonised).
5. Custom-fixes JSON migration via ``randonneur``, then strict match.
6. Relaxed 3-field match (drop ``reference product``) — catches stale or
   capitalised refprod fields that the strict pass missed.
7. Names still in SimaPro form (``RefProd {LOC}| activity | Cut-off, U``),
   read in the way the release was checked with
   (``AgribalyseRelease.simapro_form_matching``):

   * ``resolver`` (3.2): ``SimaproFormResolver`` finds the activity; the
     same unit and a unique activity are required.
   * ``decomposition`` (4.0): the composite name, with the 4.0-only
     ``- Adapted from Ecoinvent`` provenance suffix, is parsed into catalog
     fields and matched strict-then-relaxed. Covers the activities ecoinvent
     3.10+ renamed and every edge orphaned by the embedded-stub deletion.

Each strict / relaxed match resolves to ``(database, code)`` only when
the catalog returns exactly one activity for the key — same conservative
behaviour as ``bw2io.match_database``, which leaves ambiguous keys
unlinked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import randonneur as rn

from config import Settings
from core.logging import Logging
from matching.audit import DropTallyTracker
from matching.ecoinvent_catalog import EcoinventCatalog
from matching.simapro_form_resolver import SimaproFormResolver
from readers import JsonOrGzJsonReader
from registry import MappingRegistry
from transforms.strategies.units import ChangeElectricityUnitMjToKwh, RescaleExchange


@dataclass(frozen=True)
class TechnosphereMatchStats:
    n_total: int
    n_linked: int
    n_unit_conversions_applied: int
    custom_fixes_applied: int
    n_simapro_form_linked: int = 0
    n_simapro_form_unit_mismatch: int = 0
    ademe_targets_applied: int = 0


# ``RefProd {LOC}| activity | Cut-off, U[ - Adapted from Ecoinvent U]``.
# The provenance suffix (with its own trailing S/U) is 4.0-only; the
# library segment is what identifies the name as an ecoinvent reference.
SIMAPRO_FORM_RE = re.compile(
    r"^(?P<refprod>[^{|]+?)\s*\{(?P<loc>[^}]+)\}\s*\|\s*(?P<act>[^|]+?)\s*\|"
    r"\s*Cut-?off, [SU](?:\s*-\s*Adapted from Ecoinvent(?:\s+[SU])?)?\s*$"
)


@dataclass
class TechnosphereMatcher:
    settings: Settings
    registry: MappingRegistry
    catalog: EcoinventCatalog
    drops: DropTallyTracker
    json: JsonOrGzJsonReader = None  # type: ignore[assignment]
    redirects: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)
    """ecoinvent activity → rebuilt unit copy (``UnitCopyRebuilder``). Applies to
    SimaPro-form references only: those are the inputs that named the copy."""
    name_redirects: dict[str, tuple[str, str]] = field(default_factory=dict)
    """SimaPro name → rebuilt dataset, for stripped blocks that are not a whole
    ecoinvent activity (ADEME's combustion extracts)."""

    def __post_init__(self) -> None:
        if self.json is None:
            object.__setattr__(self, "json", JsonOrGzJsonReader())

    @property
    def _log(self):
        return Logging.get(__name__)

    def match(self, sp) -> TechnosphereMatchStats:
        """Apply the four-stage technosphere link chain via ``EcoinventCatalog``."""
        ei_db = self.settings.ecoinvent_db_name

        # 0. Datasets rebuilt under their SimaPro name (ADEME's combustion
        # extracts): link them before any pass can read the ecoinvent name
        # quoted inside theirs.
        self._link_named(sp.data)

        # 1. Electricity units → kWh.
        sp.data = ChangeElectricityUnitMjToKwh()(sp.data)

        # 2. First strict pass.
        self._link_strict(sp.data, ei_db)

        # 3. Registry-driven unit conversions for unlinked technosphere flows.
        n_unit = self._apply_unit_conversions(sp)

        # 4. Strict pass again now that units may have shifted.
        self._link_strict(sp.data, ei_db)

        # 5. Committed curated datapackages: the 3.2-era custom fixes plus
        # the 4.0 legacy-waste successors (retired ecoinvent-2 waste
        # datasets → their 3.11 successors). Applied to unlinked edges
        # only, then strict-linked.
        n_custom = 0
        for fixes_path in (
            self.settings.paths.custom_technosphere_fixes_json,
            self.settings.paths.legacy_waste_successors_json,
        ):
            if not fixes_path.exists():
                continue
            data = self.json.read(fixes_path)
            sp.data = rn.migrate_edges(
                graph=sp.data,
                migrations={"replace": data.get("replace", [])},
                config=rn.MigrationConfig(
                    edges_label="exchanges",
                    edge_filter=lambda x: not x.get("input"),
                ),
            )
            self._link_strict(sp.data, ei_db)
            n_custom += len(data.get("replace", []))

        # 5b. ADEME targets from the REGISTRY (optional, licensed-local):
        # exact ecoinvent 3.11 targets recovered from the AGB 4.0 W/EI
        # export's "Original name from ecoinvent 3.11" comments and
        # materialised by the registry builder. Covers SimaPro renames and
        # elisions no name-based pass can resolve; only unlinked edges are
        # rewritten, then the strict pass links them.
        n_ademe = 0
        ademe_migrations = self.registry.ademe_replace_migrations()
        if ademe_migrations:
            sp.data = rn.migrate_edges(
                graph=sp.data,
                migrations={"replace": ademe_migrations},
                config=rn.MigrationConfig(
                    edges_label="exchanges",
                    edge_filter=lambda x: not x.get("input"),
                ),
            )
            self._link_strict(sp.data, ei_db)
            n_ademe = len(ademe_migrations)

        # 6. Relaxed match (drop reference_product) — catches stale labels.
        self._link_relaxed(sp.data, ei_db)

        # 7. SimaPro-form decomposition for the residue every prior pass
        # left unlinked (conservative: parses the composite name locally,
        # never mutates exchange fields).
        # Which of the two readings applies is a property of the release.
        n_form_unit = 0
        if self.settings.release.simapro_form_matching == "resolver":
            n_simapro_form, n_form_unit = self._link_simapro_form_resolved(sp.data, ei_db)
        else:
            n_simapro_form = self._link_simapro_form(sp.data, ei_db)

        n_total, n_linked = self._counts(sp.data)
        self._log.info(
            "technosphere.matched",
            n_total=n_total,
            n_linked=n_linked,
            unit_conversions=n_unit,
            custom_fixes=n_custom,
            simapro_form=n_simapro_form,
            simapro_form_unit_mismatch=n_form_unit,
            ademe_targets=n_ademe,
        )
        return TechnosphereMatchStats(
            n_total=n_total,
            n_linked=n_linked,
            n_unit_conversions_applied=n_unit,
            custom_fixes_applied=n_custom,
            n_simapro_form_linked=n_simapro_form,
            n_simapro_form_unit_mismatch=n_form_unit,
            ademe_targets_applied=n_ademe,
        )

    # ------------------------------------------------------------------
    # Catalog-backed match passes.

    def _link_strict(self, sp_data: list[dict], ei_db: str) -> int:
        """Strict 4-field match: (name, unit, location, reference product)."""
        n = 0
        for ds in sp_data:
            for exc in ds.get("exchanges", []):
                if not self._is_unlinked_technosphere(exc):
                    continue
                hit = self.catalog.match_full(
                    ei_db,
                    exc.get("name", ""),
                    exc.get("unit", ""),
                    exc.get("location", ""),
                    exc.get("reference product", ""),
                )
                if hit is not None:
                    exc["input"] = (hit.db, hit.code)
                    n += 1
        return n

    def _link_relaxed(self, sp_data: list[dict], ei_db: str) -> int:
        """3-field match without ``reference product``."""
        n = 0
        for ds in sp_data:
            for exc in ds.get("exchanges", []):
                if not self._is_unlinked_technosphere(exc):
                    continue
                hit = self.catalog.match_relaxed(
                    ei_db,
                    exc.get("name", ""),
                    exc.get("unit", ""),
                    exc.get("location", ""),
                )
                if hit is not None:
                    exc["input"] = (hit.db, hit.code)
                    n += 1
        return n

    def _link_named(self, sp_data: list[dict]) -> int:
        if not self.name_redirects:
            return 0
        n = 0
        for ds in sp_data:
            for exc in ds.get("exchanges", []):
                if not self._is_unlinked_technosphere(exc):
                    continue
                named = self.name_redirects.get(exc.get("name", "") or "")
                if named is not None:
                    exc["input"] = named
                    n += 1
        return n

    def _link_simapro_form_resolved(self, sp_data: list[dict], ei_db: str) -> tuple[int, int]:
        """Link exchanges still named in SimaPro form through ``SimaproFormResolver``.

        Same unit required, unique activity required; the exchange takes the
        labels of the activity it resolves to. Returns ``(linked, unit_mismatch)``.
        """
        resolver = SimaproFormResolver(catalog=self.catalog, ei_db=ei_db)
        n_linked = 0
        n_unit_mismatch = 0
        for ds in sp_data:
            for exc in ds.get("exchanges", []):
                if not self._is_unlinked_technosphere(exc):
                    continue
                named = self.name_redirects.get(exc.get("name", ""))
                if named is not None:
                    exc["input"] = named
                    n_linked += 1
                    continue
                hit = resolver.resolve(exc.get("name", ""))
                if hit is None:
                    continue
                if (exc.get("unit") or "").strip().lower() != hit.unit.strip().lower():
                    n_unit_mismatch += 1
                    continue
                exc["input"] = self.redirects.get((hit.db, hit.code), (hit.db, hit.code))
                exc["name"] = hit.name
                exc["location"] = hit.location
                exc["reference product"] = hit.reference_product
                n_linked += 1
        return n_linked, n_unit_mismatch

    def _link_simapro_form(self, sp_data: list[dict], ei_db: str) -> int:
        """Decompose composite SimaPro names and match against the catalog.

        SimaPro elides the product from the activity segment when one
        contains the other (``Avocado {GLO}| production`` is ecoinvent's
        ``avocado production``; ``Electricity, low voltage {FR}| market
        for`` is ``market for electricity, low voltage``), so three name
        candidates are tried in order: the activity segment verbatim,
        then the two product-recombined forms. Each candidate runs the
        strict 4-field match first and the relaxed 3-field match second;
        the first unique hit wins.
        """
        n = 0
        for ds in sp_data:
            for exc in ds.get("exchanges", []):
                if not self._is_unlinked_technosphere(exc):
                    continue
                named = self.name_redirects.get(exc.get("name", "") or "")
                if named is not None:
                    exc["input"] = named
                    n += 1
                    continue
                m = SIMAPRO_FORM_RE.match(exc.get("name", "") or "")
                if m is None:
                    continue
                refprod = m.group("refprod").strip()
                loc = m.group("loc").strip()
                act = m.group("act").strip()
                unit = exc.get("unit", "")
                hit = None
                for name in (act, f"{act} {refprod}", f"{refprod} {act}"):
                    hit = self.catalog.match_full(ei_db, name, unit, loc, refprod)
                    if hit is None:
                        hit = self.catalog.match_relaxed(ei_db, name, unit, loc)
                    if hit is not None:
                        break
                if hit is not None:
                    exc["input"] = self.redirects.get((hit.db, hit.code), (hit.db, hit.code))
                    n += 1
        return n

    @staticmethod
    def _is_unlinked_technosphere(exc: dict) -> bool:
        return exc.get("type") == "technosphere" and not exc.get("input")

    # ------------------------------------------------------------------
    # Unit conversion (registry-driven).

    def _apply_unit_conversions(self, sp) -> int:
        """Rescale unlinked technosphere exchanges via the registry's unit_conversions."""
        conversions = self.registry.unit_converter
        n = 0
        for proc in sp.data:
            for exc in proc.get("exchanges", []):
                if exc.get("input"):
                    continue
                if exc.get("type") != "technosphere":
                    continue
                src_unit = (exc.get("unit") or "").strip()
                if not src_unit:
                    continue
                for row in conversions.conversions_df.itertuples(index=False):
                    if row.source_unit.lower() != src_unit.lower():
                        continue
                    multiplier = conversions.multiplier(src_unit, row.target_unit)
                    if multiplier is None:
                        continue
                    RescaleExchange.apply(exc, multiplier)
                    exc["unit"] = row.target_unit
                    n += 1
                    break
        return n

    @staticmethod
    def _counts(sp_data: list[dict]) -> tuple[int, int]:
        total = 0
        linked = 0
        for p in sp_data:
            for e in p.get("exchanges", []):
                if e.get("type") == "technosphere":
                    total += 1
                    if "input" in e:
                        linked += 1
        return total, linked
