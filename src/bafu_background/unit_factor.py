"""``UnitFactor``: how many units of one spelling make one unit of another.

Agribalyse / ecoinvent write ``kilowatt hour``, BAFU ``kWh`` or ``MJ``. Only
units of the same quantity convert; a change of quantity (kg of fertiliser to
kg of nitrogen, m3 of gas to MJ) needs ADEME's conversion factor.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import ClassVar


@dataclass(frozen=True)
class UnitFactor:
    # canonical unit -> (quantity, size in the quantity's base unit)
    UNITS: ClassVar[MappingProxyType] = MappingProxyType(
        {
            "kilogram": ("mass", 1.0),
            "gram": ("mass", 1e-3),
            "ton": ("mass", 1e3),
            "megajoule": ("energy", 1.0),
            "kilowatt hour": ("energy", 3.6),
            "cubic meter": ("volume", 1.0),
            "litre": ("volume", 1e-3),
            "square meter": ("area", 1.0),
            "hectare": ("area", 1e4),
            "meter": ("length", 1.0),
            "kilometer": ("length", 1e3),
            "ton kilometer": ("freight", 1.0),
            "kilogram kilometer": ("freight", 1e-3),
            "person kilometer": ("passenger transport", 1.0),
            "hour": ("time", 1.0),
            "day": ("time", 24.0),
            "year": ("time", 8760.0),
            "unit": ("items", 1.0),
            "square meter-year": ("area time", 1.0),
            "meter-year": ("length time", 1.0),
            "cubic meter-year": ("volume time", 1.0),
            "kilo becquerel": ("activity", 1.0),
            "livestock unit": ("livestock", 1.0),
        }
    )
    ALIASES: ClassVar[MappingProxyType] = MappingProxyType(
        {
            "kg": "kilogram",
            "g": "gram",
            "t": "ton",
            "mj": "megajoule",
            "kwh": "kilowatt hour",
            "m3": "cubic meter",
            "l": "litre",
            "liter": "litre",
            "m2": "square meter",
            "ha": "hectare",
            "m": "meter",
            "km": "kilometer",
            "tkm": "ton kilometer",
            "t*km": "ton kilometer",
            "kgkm": "kilogram kilometer",
            "kg*km": "kilogram kilometer",
            "pkm": "person kilometer",
            "p*km": "person kilometer",
            "h": "hour",
            "hr": "hour",
            "d": "day",
            "a": "year",
            "p": "unit",
            "item(s)": "unit",
            "items": "unit",
            "m2a": "square meter-year",
            "m2*a": "square meter-year",
            "m2*year": "square meter-year",
            "ma": "meter-year",
            "m*a": "meter-year",
            "m3a": "cubic meter-year",
            "m3*a": "cubic meter-year",
            "kbq": "kilo becquerel",
            "lu": "livestock unit",
        }
    )

    def canonical(self, unit: str | None) -> str | None:
        if unit is None:
            return None
        key = " ".join(str(unit).lower().replace("_", " ").split())
        key = self.ALIASES.get(key, key)
        return key if key in self.UNITS else None

    def between(self, from_unit: str | None, to_unit: str | None) -> float | None:
        """Units of ``to_unit`` in one ``from_unit``; ``None`` when the units are
        unknown or measure different quantities."""
        source, target = self.canonical(from_unit), self.canonical(to_unit)
        if source is None or target is None:
            return None
        (from_quantity, from_size), (to_quantity, to_size) = self.UNITS[source], self.UNITS[target]
        if from_quantity != to_quantity:
            return None
        return from_size / to_size
