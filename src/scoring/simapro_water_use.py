"""Water use scored per exchange, the way SimaPro scores it.

ADEME computed the AGRIBALYSE 3.2 water-use scores in SimaPro with the
adapted EF 3.1 method (``source/EF3.1 (adapted) (1).XLSX``). That method does
not give a water flow one factor. It gives a factor per SimaPro flow *name*,
and the names carry the region: ``Water, river, FR`` (withdrawn) and
``Water, FR`` (released) have the French factor with opposite signs,
``Water, river, US`` the American one. Releases to the ocean score zero, and
so do releases to long-term groundwater named with a region or ``GLO``.
Water to air is not characterised, and a name the method does not list scores
zero. When the exchange's own sub-compartment has no factor, SimaPro uses the
compartment's ``(unspecified)`` factor: the plain ``Water`` and ``Turbined
water`` are not listed for long-term groundwater, so a release of that name
there scores as an ``(unspecified)`` release.

A biosphere matrix with one row per elementary flow cannot carry this. One
row, ``Water`` to surface water, receives the releases of every country, and
one row can receive exchanges SimaPro scores differently (``Turbined water``
and ``Waste water`` both link to ``Water``). Factors per row therefore fail
whichever way they are set: the attempts recorded in
``cli/build_method_cfs_registry.py`` (May 2026) gave rows SimaPro's ± factors
and lost the balance of every cooling and turbine process.

So :class:`SimaProWaterUse` resolves SimaPro's factor for every non-zero
entry of ``B``, and the package carries the difference to the flow-level
factors ``q`` as the water-use correction row::

    correction[j] = sum_i (f[i, j] - q[i]) * B[i, j]

so that ``q @ B @ x + correction @ x`` is SimaPro's score.

Where the factor of an entry ``(flow i, column j)`` comes from:

* An AGRIBALYSE process, and an allocated child the CSV reader made of one:
  its own exchanges linked to row ``i``, by the SimaPro name each carried in
  the CSV and its compartment. Several exchanges on one row give the row
  their amount-weighted factor, so the entry scores exactly as the
  exchanges would.
* A column the Allocator split from an AGRIBALYSE process: the parent's
  exchanges.
* An ecoinvent process, a process rebuilt from the user's ecoinvent, and any
  entry no exchange explains: the flow, named as SimaPro's regionalised
  ecoinvent library names it (``Water, river, <location>``), with the
  location of the row (rows created for one region, ``<code>@FR``) or else of
  the process (an Allocator child takes its parent's); then ``GLO``, then
  the plain name, then ``<name>/m3``. A rebuilt process has the location of
  the ecoinvent activity it was rebuilt from: in SimaPro its block is a copy
  of that activity's, so its water flows are named with that location. Lines
  ADEME wrote itself into such a process are scored by their own names. The
  exception are ADEME's adapted *system* processes (``… | Cut-off, S -
  Adapted from Ecoinvent U``, the plastics processing of 4.0): their blocks
  hold the flows under the location in their own name, French for ``{FR}``.

SimaPro's factors are per m³ or per kg of water. ``f[i, j]`` is per unit of
row ``i``, the unit ``B`` holds the amount in, which is not always m³: ADEME's
``Waste water`` (180 kg per tonne of shrimp feed) links to a mass row. An
exchange or a row in a unit that is no quantity of water is refused.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, ClassVar

import numpy as np
import pandas as pd
from scipy import sparse as sp

from ef.simapro_cf_table import SimaProEFCfTable
from scoring.exchange_frame_builder import ExchangeFrameBuilder
from scoring.matrix_builder import BuiltMatrix


@dataclass(frozen=True)
class SimaProWaterUseFactors:
    """The ``Water use`` rows of SimaPro's adapted EF 3.1 method, per m³.

    Keyed by SimaPro's own ``(compartment, sub_compartment, name)``. SimaPro
    lists most flows twice, per m³ and per kg (``…/kg``); both are kept, the
    kg factors multiplied by 1000, so that every factor here is per m³.
    :class:`SimaProWaterUse` turns them into factors per unit of each row.
    """

    per_m3: Mapping[tuple[str, str, str], float]

    METHOD: ClassVar[str] = "Water use"
    UNSPECIFIED: ClassVar[str] = "(unspecified)"
    GLOBAL: ClassVar[str] = "GLO"
    _TO_M3: ClassVar[Mapping[str, float]] = MappingProxyType({"m3": 1.0, "kg": 1000.0})

    # Our contexts carry ecoinvent spellings (bw_simapro_csv normalises the
    # CSV's), SimaPro's table its own. Only the compartments the method
    # characterises are listed; every other compartment scores zero.
    _COMPARTMENT: ClassVar[Mapping[str, str]] = MappingProxyType(
        {
            "natural resource": "Raw",
            "resources": "Raw",
            "raw": "Raw",
            "water": "Water",
            "emissions to water": "Water",
        }
    )
    _WATER_SUB: ClassVar[Mapping[str, str]] = MappingProxyType(
        {
            "": "(unspecified)",
            "unspecified": "(unspecified)",
            "(unspecified)": "(unspecified)",
            "surface water": "river",
            "river": "river",
            "ocean": "ocean",
            "ground-": "groundwater",
            "groundwater": "groundwater",
            "ground-, long-term": "groundwater, long-term",
            "groundwater, long-term": "groundwater, long-term",
        }
    )

    @classmethod
    def from_table(cls, table: pd.DataFrame) -> SimaProWaterUseFactors:
        rows = table[table["simapro_method"] == cls.METHOD]
        per_m3: dict[tuple[str, str, str], float] = {}
        for comp, sub, name, cf, unit in zip(
            rows["compartment"],
            rows["sub_compartment"],
            rows["name"],
            rows["cf"],
            rows["flow_unit"],
            strict=True,
        ):
            scale = cls._TO_M3.get(str(unit))
            if scale is None:
                raise ValueError(
                    f"SimaPro water-use factor for {name!r} is per {unit!r}; "
                    f"only {sorted(cls._TO_M3)} can be scored against amounts in m3"
                )
            per_m3[(str(comp), str(sub), str(name))] = float(cf) * scale
        return cls(per_m3=MappingProxyType(per_m3))

    @classmethod
    def load(cls, xlsx_path: Path, cache_path: Path) -> SimaProWaterUseFactors:
        """Read the factors from SimaPro's export (or its parsed cache when
        the export itself is absent). Refuses a table without the method,
        since scoring water use without it would silently score zero."""
        if xlsx_path.exists():
            table = SimaProEFCfTable(xlsx_path=xlsx_path, cache_path=cache_path).df
        elif cache_path.exists():
            table = pd.read_parquet(cache_path)
        else:
            raise FileNotFoundError(
                f"SimaPro EF 3.1 (adapted) method export not found: {xlsx_path} "
                f"(nor its parsed cache {cache_path}); water use is scored with it"
            )
        factors = cls.from_table(table)
        if not factors.per_m3:
            raise ValueError(f"{xlsx_path.name} has no {cls.METHOD!r} rows")
        return factors

    @classmethod
    def compartment(cls, context: Iterable[Any] | None) -> tuple[str, str] | None:
        """SimaPro's ``(compartment, sub_compartment)`` for one of our
        contexts, or ``None`` for a compartment the method does not
        characterise."""
        parts = [str(p).strip().lower() for p in (context or ())]
        if not parts or parts[0] not in cls._COMPARTMENT:
            return None
        compartment = cls._COMPARTMENT[parts[0]]
        sub = parts[1] if len(parts) > 1 else ""
        if compartment == "Water":
            return compartment, cls._WATER_SUB.get(sub, sub)
        return compartment, sub or cls.UNSPECIFIED

    def for_name(self, compartment: str, sub_compartment: str, name: str) -> float | None:
        """SimaPro's factor for an exchange: its own sub-compartment, else the
        compartment's ``(unspecified)`` factor; ``None`` when the method does
        not list the name."""
        for key in (
            (compartment, sub_compartment, name),
            (compartment, self.UNSPECIFIED, name),
        ):
            if key in self.per_m3:
                return self.per_m3[key]
        return None

    def for_location(
        self, compartment: str, sub_compartment: str, base_name: str, location: str
    ) -> tuple[float | None, str]:
        """SimaPro's factor for a flow of a process at ``location``, named as
        the regionalised ecoinvent library names it, and which name gave it:
        ``<base>, <location>`` (``regional``), else ``<base>, GLO``
        (``glo``), else ``<base>`` or ``<base>/m3`` (``plain``), else
        ``not_listed`` with no factor. Each name is looked up in its own
        sub-compartment, then in ``(unspecified)``."""
        if location:
            regional = self.for_name(compartment, sub_compartment, f"{base_name}, {location}")
            if regional is not None:
                return regional, "regional"
        for name, how in (
            (f"{base_name}, {self.GLOBAL}", "glo"),
            (base_name, "plain"),
            (f"{base_name}/m3", "plain"),
        ):
            factor = self.for_name(compartment, sub_compartment, name)
            if factor is not None:
                return factor, how
        return None, "not_listed"


@dataclass(frozen=True)
class WaterFlow:
    """A biosphere row SimaPro's water method characterises, in its terms."""

    compartment: str
    sub_compartment: str
    base_name: str
    region: str = ""
    #: m³ of water per unit of the row, so that a factor per m³ becomes one
    #: per unit of the row.
    m3_per_unit: float = 1.0


@dataclass(frozen=True)
class WaterUseCorrection:
    """The correction row and how its entries were resolved."""

    row: sp.csr_matrix
    counts: Mapping[str, int]


@dataclass(frozen=True)
class SimaProWaterUse:
    """SimaPro's water-use factor for every entry of ``B``. See the module
    docstring for the rule; build it with :meth:`from_sources`."""

    factors: SimaProWaterUseFactors
    #: ``(biosphere flow id, dataset id)`` → amount-weighted factor of the
    #: dataset's exchanges linked to that flow.
    exchange_factors: Mapping[tuple[int, int], float]
    #: Biosphere flow id → its identity in SimaPro's terms (water flows only).
    flows: Mapping[int, WaterFlow]
    #: Process (column or dataset) id → its location.
    locations: Mapping[int, str]
    #: Allocator child column id → the dataset it was split from.
    parents: Mapping[int, int] = field(default_factory=dict)
    #: SimaPro names the method does not list, of AGRIBALYSE exchanges linked
    #: to a water row (they score zero, as in SimaPro), with exchange counts.
    unlisted_names: Mapping[str, int] = field(default_factory=dict)

    # ecoinvent resource names SimaPro spells differently.
    _RESOURCE_NAMES: ClassVar[Mapping[str, str]] = MappingProxyType(
        {"water, well, in ground": "Water, well"}
    )
    # ADEME's adapted system processes; the group is the location in the name.
    _SYSTEM_COPY: ClassVar[re.Pattern[str]] = re.compile(
        r"\{([^}]+)\}.*\| Cut-off, S - Adapted from Ecoinvent"
    )
    # Where ``RegionalSourceNameSnapshotter`` keeps the name each exchange
    # carried in the CSV, before any flow mapping renamed it.
    SOURCE_NAME_KEY: ClassVar[str] = "_regional_source_name"
    #: m³ of water per unit, for the units an exchange or a row comes in. A
    #: kilogram is a litre, as in SimaPro, whose factor per kg is its factor
    #: per m³ over 1,000.
    M3_PER_UNIT: ClassVar[Mapping[str, float]] = MappingProxyType(
        {
            "cubic meter": 1.0,
            "m3": 1.0,
            "litre": 1e-3,
            "liter": 1e-3,
            "l": 1e-3,
            "kilogram": 1e-3,
            "kg": 1e-3,
        }
    )

    @classmethod
    def from_sources(
        cls,
        *,
        factors: SimaProWaterUseFactors,
        sp_data: Iterable[dict],
        biosphere_catalog: pd.DataFrame,
        ei_catalog: pd.DataFrame,
        synthetic_provenance: Mapping[int, tuple[int, int]] | None = None,
    ) -> SimaProWaterUse:
        flow_id = ExchangeFrameBuilder.flow_id_for
        if "unit" not in biosphere_catalog.columns:
            raise ValueError(
                "the biosphere catalog has no 'unit' column; water-use factors are "
                "per unit of each row"
            )
        row_units = {
            flow_id((str(db), str(code))): str(unit)
            for db, code, unit in zip(
                biosphere_catalog["database"],
                biosphere_catalog["code"],
                biosphere_catalog["unit"],
                strict=True,
            )
        }
        flows = cls._water_flows(factors, biosphere_catalog)
        ei_locations: dict[int, str] = {}
        if not ei_catalog.empty:
            for db, code, location in zip(
                ei_catalog["database"], ei_catalog["code"], ei_catalog["location"], strict=True
            ):
                if isinstance(location, str) and location:
                    ei_locations[flow_id((str(db), str(code)))] = location
        exchange_factors, locations, unlisted = cls._from_sp_data(
            factors, sp_data, flows, row_units, ei_locations
        )
        locations.update(ei_locations)
        return cls(
            factors=factors,
            exchange_factors=MappingProxyType(exchange_factors),
            flows=MappingProxyType(flows),
            locations=MappingProxyType(locations),
            parents=MappingProxyType(
                {
                    int(child): int(parent)
                    for child, (parent, _) in (synthetic_provenance or {}).items()
                }
            ),
            unlisted_names=MappingProxyType(dict(unlisted.most_common())),
        )

    @classmethod
    def _from_sp_data(
        cls,
        factors: SimaProWaterUseFactors,
        sp_data: Iterable[dict],
        flows: Mapping[int, WaterFlow],
        row_units: Mapping[int, str],
        ei_locations: Mapping[int, str],
    ) -> tuple[dict[tuple[int, int], float], dict[int, str], Counter[str]]:
        """Exchange factors per ``(row, dataset)``, dataset locations, and the
        unlisted names on the rows kept.

        Every exchange in a compartment the method characterises enters the
        factor of its row, an unlisted name with zero: SimaPro's score of the
        exchanges (factor per m³ times amount in m³) over their amount in the
        unit of the row, which is the entry of ``B``. A row is kept when it is
        a water row or a listed exchange reaches it; the others (``Copper,
        ion`` to water, ``Occupation, …`` from resources) score zero either
        way and stay out of the map and the report.

        A process rebuilt from the user's ecoinvent holds ADEME's own lines,
        which have a SimaPro name and compartment, and ecoinvent's exchanges,
        which have neither. Where both reach one row, ecoinvent's enter its
        factor by flow and location; a row only ecoinvent's reach stays out
        of the map and is scored that way by :meth:`factor`."""
        flow_id = ExchangeFrameBuilder.flow_id_for
        water = set(flows)
        weighted: dict[tuple[int, int], float] = {}
        amounts: dict[tuple[int, int], float] = {}
        listed: set[tuple[int, int]] = set()
        unlisted_by_key: dict[tuple[int, int], Counter[str]] = {}
        unconvertible: dict[tuple[int, int], set[tuple[str, str, str]]] = {}
        locations: dict[int, str] = {}
        for ds in sp_data:
            if ds.get("type") == "product":
                continue
            dataset = flow_id((str(ds.get("database")), str(ds.get("code"))))
            location = ds.get("location")
            if isinstance(location, str) and location:
                locations[dataset] = location
            source = str((ds.get("tags") or {}).get("rebuilt_from") or "")
            if dataset not in locations and source:
                # ``<database>:<code>`` of the ecoinvent activity. The CSV
                # gives an adapted dataset no geography of its own.
                system = cls._SYSTEM_COPY.search(str(ds.get("name") or ""))
                place = (
                    system.group(1)
                    if system
                    else ei_locations.get(flow_id(tuple(source.split(":", 1))))
                )
                if place:
                    locations[dataset] = place
            from_ecoinvent: dict[tuple[int, int], float] = {}
            for exc in ds.get("exchanges", ()):
                if exc.get("type") != "biosphere":
                    continue
                linked = exc.get("input")
                if not isinstance(linked, (list, tuple)) or len(linked) != 2:
                    continue
                key = (flow_id((str(linked[0]), str(linked[1]))), dataset)
                if source and not exc.get("context"):
                    # ecoinvent's own exchange, in the unit of its row.
                    from_ecoinvent[key] = from_ecoinvent.get(key, 0.0) + float(
                        exc.get("amount") or 0.0
                    )
                    continue
                where = factors.compartment(exc.get("context"))
                if where is None:
                    continue
                name = str(exc.get(cls.SOURCE_NAME_KEY) or exc.get("name") or "")
                unit, row_unit = str(exc.get("unit")), str(row_units.get(key[0]))
                m3_per_unit = cls.M3_PER_UNIT.get(unit)
                factor = factors.for_name(where[0], where[1], name)
                if factor is None:
                    unlisted_by_key.setdefault(key, Counter())[name] += 1
                    factor = 0.0
                elif m3_per_unit is None:
                    raise ValueError(
                        f"{name!r} in {ds.get('code')!r} is in {unit!r}: SimaPro scores it "
                        f"per m3 or per kg of water, and {unit!r} is neither"
                    )
                else:
                    listed.add(key)
                amount = float(exc.get("amount") or 0.0)
                in_row = cls._in_unit(amount, unit, row_unit)
                if in_row is None:
                    unconvertible.setdefault(key, set()).add((name, unit, row_unit))
                    in_row = 0.0
                weighted[key] = weighted.get(key, 0.0) + factor * amount * (m3_per_unit or 0.0)
                amounts[key] = amounts.get(key, 0.0) + in_row
            for key, amount in from_ecoinvent.items():
                flow = flows.get(key[0])
                if key not in amounts or flow is None:
                    continue
                factor, _ = cls._flow_factor(factors, flow, locations.get(dataset, ""))
                weighted[key] += factor * amount
                amounts[key] += amount
        exchange_factors: dict[tuple[int, int], float] = {}
        unlisted: Counter[str] = Counter()
        for key, total in amounts.items():
            if key not in listed and key[0] not in water:
                continue
            if key in unconvertible:
                raise ValueError(
                    f"cannot express {sorted(unconvertible[key])} (name, unit, row unit) "
                    "in the unit of the row they link to, so the row's water-use factor "
                    "would be wrong"
                )
            exchange_factors[key] = weighted[key] / total if total else 0.0
            unlisted.update(unlisted_by_key.get(key, Counter()))
        return exchange_factors, locations, unlisted

    @classmethod
    def _in_unit(cls, amount: float, unit: str, row_unit: str) -> float | None:
        """``amount`` (in ``unit``) in the unit of its row, as ``B`` holds it;
        ``None`` when the two units are different and not both water."""
        if unit == row_unit:
            return amount
        m3_per_unit, m3_per_row_unit = cls.M3_PER_UNIT.get(unit), cls.M3_PER_UNIT.get(row_unit)
        if m3_per_unit is None or m3_per_row_unit is None:
            return None
        return amount * m3_per_unit / m3_per_row_unit

    @classmethod
    def _water_flows(
        cls, factors: SimaProWaterUseFactors, biosphere_catalog: pd.DataFrame
    ) -> dict[int, WaterFlow]:
        """The catalog's flows SimaPro's method characterises: those whose
        name has a global factor in their compartment."""
        flow_id = ExchangeFrameBuilder.flow_id_for
        regions = (
            biosphere_catalog["region"]
            if "region" in biosphere_catalog.columns
            else pd.Series([""] * len(biosphere_catalog), index=biosphere_catalog.index)
        )
        flows: dict[int, WaterFlow] = {}
        for db, code, name, categories, region, unit in zip(
            biosphere_catalog["database"],
            biosphere_catalog["code"],
            biosphere_catalog["name"],
            biosphere_catalog["categories"],
            regions,
            biosphere_catalog["unit"],
            strict=True,
        ):
            where = factors.compartment(list(categories) if categories is not None else [])
            if where is None:
                continue
            base = cls._RESOURCE_NAMES.get(str(name).lower(), str(name))
            factor, _ = factors.for_location(where[0], where[1], base, "")
            if factor is None:
                continue
            m3_per_unit = cls.M3_PER_UNIT.get(str(unit))
            if m3_per_unit is None:
                raise ValueError(
                    f"water flow {name!r} ({db}, {code}) is in {unit!r}: SimaPro scores it "
                    "per m3 or per kg of water"
                )
            flows[flow_id((str(db), str(code)))] = WaterFlow(
                compartment=where[0],
                sub_compartment=where[1],
                base_name=base,
                region=str(region) if isinstance(region, str) else "",
                m3_per_unit=m3_per_unit,
            )
        return flows

    def factor(self, flow_id: int, column_id: int) -> tuple[float, str]:
        """SimaPro's factor for ``B[flow, column]`` and how it was resolved."""
        dataset = self.parents.get(column_id, column_id)
        from_exchanges = self.exchange_factors.get((flow_id, dataset))
        if from_exchanges is not None:
            return from_exchanges, "exchange_name"
        flow = self.flows.get(flow_id)
        if flow is None:
            return 0.0, "not_characterised"
        location = self.locations.get(column_id) or self.locations.get(dataset, "")
        return self._flow_factor(self.factors, flow, location)

    @staticmethod
    def _flow_factor(
        factors: SimaProWaterUseFactors, flow: WaterFlow, location: str
    ) -> tuple[float, str]:
        """Factor per unit of ``flow``'s row in a process at ``location``, and
        which name gave it. A row created for one region has that region."""
        factor, how = factors.for_location(
            flow.compartment, flow.sub_compartment, flow.base_name, flow.region or location
        )
        return (factor * flow.m3_per_unit if factor is not None else 0.0), how

    def correction(
        self,
        *,
        biosphere: BuiltMatrix,
        technosphere: BuiltMatrix,
        global_cf: pd.DataFrame,
    ) -> WaterUseCorrection:
        """The ``(1, n_activities)`` row turning ``q @ B`` into SimaPro's
        score. ``global_cf`` is the method's ``(flow_id, cf)`` table."""
        n_rows, n_cols = biosphere.matrix.shape
        # ``q`` must be the package's own ``Q``, so a flow listed twice adds
        # up, as in ``CharacterizationBuilder``.
        q = np.zeros(n_rows)
        for fid, cf in zip(global_cf["flow_id"], global_cf["cf"], strict=True):
            idx = biosphere.row_id_to_idx.get(int(fid))
            if idx is not None:
                q[idx] += float(cf)
        # ``BiosphereBuilder`` gives every flow id its own row, so no row has
        # two ids to choose between.
        row_ids = np.zeros(n_rows, dtype=np.int64)
        for fid, idx in biosphere.row_id_to_idx.items():
            row_ids[idx] = fid
        col_ids = np.zeros(n_cols, dtype=np.int64)
        for cid, idx in technosphere.col_id_to_idx.items():
            col_ids[idx] = cid

        # Only rows that score anything on either side can move the result.
        relevant = q != 0
        exchange_rows = {fid for fid, _ in self.exchange_factors}
        for idx, fid in enumerate(row_ids):
            if int(fid) in self.flows or int(fid) in exchange_rows:
                relevant[idx] = True

        b = biosphere.matrix.tocoo()
        keep = relevant[b.row]
        rows, cols, amounts = b.row[keep], b.col[keep], b.data[keep]
        factors = np.empty(len(rows))
        counts: Counter[str] = Counter()
        for k, (r, c) in enumerate(zip(rows, cols, strict=True)):
            factors[k], how = self.factor(int(row_ids[r]), int(col_ids[c]))
            counts[how] += 1
        delta = np.bincount(cols, weights=(factors - q[rows]) * amounts, minlength=n_cols)
        return WaterUseCorrection(
            row=sp.csr_matrix(delta.reshape(1, -1)),
            counts=MappingProxyType(dict(sorted(counts.items()))),
        )
