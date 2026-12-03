"""``RegionalBiosphereDbs`` — which biosphere databases carry regional water rows.

The regional water machinery (synthetic ``<code>@<region>`` matrix rows +
per-region AWARE CFs) applies only to flows linked into a real biosphere
database: ``biosphere3`` or an ecoinvent biosphere of any version. The
predicate is version-agnostic on purpose — the 3.2 pipeline hardcoded
``ecoinvent-3.9.1-biosphere`` in six places, which silently disabled the
whole machinery when 4.0 moved to ecoinvent 3.11.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import ClassVar


@dataclass(frozen=True)
class RegionalBiosphereDbs:
    """Version-agnostic allowlist of regional-capable biosphere databases."""

    _ECOINVENT_BIOSPHERE_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"^ecoinvent-[0-9]+(?:\.[0-9]+)*-biosphere$"
    )
    BIOSPHERE3: ClassVar[str] = "biosphere3"

    @classmethod
    def contains(cls, db_name: object) -> bool:
        if not isinstance(db_name, str) or not db_name:
            return False
        return db_name == cls.BIOSPHERE3 or bool(cls._ECOINVENT_BIOSPHERE_RE.match(db_name))
