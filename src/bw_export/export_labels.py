"""``ExportLabels`` — the version strings and names the Brightway export carries.

Everything version-specific that ends up in ``bw_package/`` (the generated
README, ``metadata/manifest.json``, the default bw2data project name) comes
from here, derived from :class:`config.Settings`. The 3.2 export hardcoded
"Agribalyse 3.2 x ecoinvent 3.9.1" in its templates; the 4.0 port makes the
system label follow the configured Agribalyse / ecoinvent / EF versions so an
ecoinvent bump never leaves stale wording in the export.
"""

from __future__ import annotations

from dataclasses import dataclass

from config import Settings


@dataclass(frozen=True)
class ExportLabels:
    """Immutable bundle of the strings that name the exported system."""

    agribalyse_version: str
    ecoinvent_version: str
    ef_version: str
    project_name: str

    @classmethod
    def from_settings(cls, settings: Settings) -> ExportLabels:
        return cls(
            agribalyse_version=settings.agribalyse_version,
            ecoinvent_version=settings.resolved_ecoinvent_version,
            ef_version=settings.ef_version,
            project_name=settings.release.bw_project_name,
        )

    @property
    def system(self) -> str:
        """Human label, e.g. ``Agribalyse 4.0 x ecoinvent 3.11 x EF v3.1``."""
        return (
            f"Agribalyse {self.agribalyse_version} x ecoinvent {self.ecoinvent_version} "
            f"x EF v{self.ef_version}"
        )

    @property
    def package_name(self) -> str:
        """The repo / distribution that produced the export."""
        return "sentier-agribalyse"

    @property
    def activities_db(self) -> str:
        return self.project_name

    @property
    def biosphere_db(self) -> str:
        return f"{self.project_name}-biosphere"

    @property
    def correction_db(self) -> str:
        return f"{self.project_name}-correction"

    def manifest_fields(self) -> dict[str, str]:
        """The version fields recorded in ``metadata/manifest.json``."""
        return {
            "agribalyse_version": self.agribalyse_version,
            "ecoinvent_version": self.ecoinvent_version,
            "ef_version": self.ef_version,
            "project_name": self.project_name,
        }
