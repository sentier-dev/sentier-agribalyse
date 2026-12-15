"""Pipeline-level settings. Frozen dataclass; pass to every component."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import ClassVar

from config.paths import Paths
from config.releases import AgribalyseRelease


@dataclass(frozen=True)
class Settings:
    """End-to-end pipeline configuration. Immutable; use ``with_*`` to evolve."""

    DEFAULT_ECOINVENT_FOR_AGRIBALYSE: ClassVar[Mapping[str, str]] = MappingProxyType(
        {version: release.ecoinvent_version for version, release in AgribalyseRelease.KNOWN.items()}
    )
    AGRIBALYSE_CSV_CHOICES: ClassVar[tuple[str, ...]] = ("auto", "full", "ecoinvent-free")

    agribalyse_version: str = field(default_factory=AgribalyseRelease.default_version)
    """``3.2`` or ``4.0``. Default: ``$DDS_AGRIBALYSE_VERSION``, else the latest.
    Every CLI takes ``--agribalyse-version``."""

    ecoinvent_version: str | None = None
    ecoinvent_system_model: str = "cutoff"
    ef_version: str = "3.1"

    project_name: str | None = None
    biosphere_db_name: str | None = None
    agribalyse_db_name: str | None = None
    ef_db_name: str = "ef"

    apply_llm_overrides: bool = True
    """``--no-llm`` toggles this. Gates BOTH LLM overrides (tier 10) AND the
    curated synonym fallback (tier 11) — fix 1.j."""

    apply_transitive_layer: bool = False
    """The 'ecoinvent flows - EF v3.1 map' transitive sheet (806 rows). Off by default."""

    agribalyse_csv: str | None = None
    """Which Agribalyse CSV to read. ``dds-link-all --csv`` always sets it: ``auto``
    (its default) reads ADEME's full export when it is in ``source/`` and the
    ecoinvent-free one otherwise; ``full`` and ``ecoinvent-free`` ask for one.
    ``None`` follows the last link's request, or ``auto`` when none was recorded.
    See ``AgribalyseCsvSource``."""

    paths: Paths = field(default_factory=Paths)

    def __post_init__(self) -> None:
        # The paths follow the settings: one version names the source files,
        # the run directories and the ecoinvent snapshot.
        wanted = (self.agribalyse_version, self.ecoinvent_version)
        if (self.paths.agribalyse_version, self.paths.ecoinvent_version) != wanted:
            synced = replace(
                self.paths,
                agribalyse_version=self.agribalyse_version,
                ecoinvent_version=self.ecoinvent_version,
            )
            object.__setattr__(self, "paths", synced)

    @property
    def release(self) -> AgribalyseRelease:
        return AgribalyseRelease.of(self.agribalyse_version)

    def with_agribalyse(self, version: str) -> Settings:
        AgribalyseRelease.of(version)
        return replace(self, agribalyse_version=version)

    @classmethod
    def default_ecoinvent_for(cls, agribalyse_version: str) -> str:
        try:
            return cls.DEFAULT_ECOINVENT_FOR_AGRIBALYSE[agribalyse_version]
        except KeyError as exc:
            supported = ", ".join(sorted(cls.DEFAULT_ECOINVENT_FOR_AGRIBALYSE))
            raise ValueError(
                f"No ADEME-native ecoinvent pairing registered for Agribalyse "
                f"{agribalyse_version!r}. Known versions: {supported}."
            ) from exc

    @property
    def resolved_ecoinvent_version(self) -> str:
        return self.ecoinvent_version or self.default_ecoinvent_for(self.agribalyse_version)

    @property
    def resolved_project_name(self) -> str:
        return self.project_name or f"agribalyse-{self.agribalyse_version}-sentier"

    @property
    def resolved_agribalyse_db_name(self) -> str:
        return self.agribalyse_db_name or f"agribalyse-{self.agribalyse_version}"

    @property
    def ecoinvent_db_name(self) -> str:
        return f"ecoinvent-{self.resolved_ecoinvent_version}-{self.ecoinvent_system_model}"

    @property
    def resolved_biosphere_db_name(self) -> str:
        return self.biosphere_db_name or f"ecoinvent-{self.resolved_ecoinvent_version}-biosphere"

    def with_ecoinvent(self, version: str | None) -> Settings:
        return replace(self, ecoinvent_version=version)

    def with_no_llm(self) -> Settings:
        return replace(self, apply_llm_overrides=False)

    def with_agribalyse_csv(self, variant: str) -> Settings:
        return replace(self, agribalyse_csv=self.checked_agribalyse_csv(variant))

    @classmethod
    def checked_agribalyse_csv(cls, variant: str) -> str:
        if variant not in cls.AGRIBALYSE_CSV_CHOICES:
            raise ValueError(
                f"Unknown Agribalyse CSV {variant!r}; choose one of "
                f"{', '.join(cls.AGRIBALYSE_CSV_CHOICES)}."
            )
        return variant
