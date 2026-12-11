"""``AgribalyseRelease`` — what differs between the Agribalyse versions.

One codebase runs every supported Agribalyse release. Everything that is
specific to a release lives here: the ecoinvent version it was built on,
the names of its source files, and the few pipeline behaviours that were
calibrated against that release's reference results.

Adding a release means adding one entry to ``AgribalyseRelease.KNOWN``
and its ``agribalyse-<version>-*`` files under ``source/``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import ClassVar


@dataclass(frozen=True)
class AgribalyseRelease:
    """Release-specific names and switches. Immutable."""

    version: str
    ecoinvent_version: str

    full_csv_name: str
    """ADEME's SimaPro export with the embedded ecoinvent copies (local only)."""

    csv_stem: str
    """Prefix of the committed ecoinvent-free archive (``<stem>_ecoinvent_free``)."""

    biosphere_flowmap_name: str
    curated_overrides_name: str

    bw_project_name: str
    """Brightway project and database name of the ``dds-build-bw-package`` export."""

    simapro_form_matching: str
    """Last technosphere pass, for names still in SimaPro form.
    ``resolver``: ``SimaproFormResolver`` (same unit required, labels rewritten).
    ``decomposition``: parse the composite name, strict then relaxed match."""

    self_loop_rule: str
    """Which self-loops ``DanglingEdgePruner`` drops.
    ``per_row``: a row that reaches the produced amount, and every substitution.
    ``netted_pair``: all rows of a pair whose summed amount reaches production."""

    canonical_biosphere_db: bool
    """Rewrite a ``biosphere3`` hit onto the ecoinvent biosphere database when
    that database carries the same code."""

    reference_synthese_name: str
    """ADEME's published results by food for this release, under ``source/``:
    the sheet "Synthese" of ADEME's food workbook, every cell kept as text.
    ``dds-backtest`` compares the scores with it."""

    reference_indicator_column: int
    """Column of climate change, the first of the 19 indicators, in that sheet.
    The 19 follow in the same order in both releases. The 4.0 sheet has no
    season code and no single score, so its indicators start two columns
    earlier than in 3.2."""

    reference_delivery_column: int
    """Column of the delivery mode (``Livraison``: ``Glacé``, ``Ambiant (long)``, …)."""

    ENV_VAR: ClassVar[str] = "DDS_AGRIBALYSE_VERSION"
    LATEST: ClassVar[str] = "4.0"
    KNOWN: ClassVar[Mapping[str, AgribalyseRelease]]

    @classmethod
    def of(cls, version: str) -> AgribalyseRelease:
        try:
            return cls.KNOWN[version]
        except KeyError as exc:
            supported = ", ".join(sorted(cls.KNOWN))
            raise ValueError(
                f"Agribalyse {version!r} is not supported. Known versions: {supported}."
            ) from exc

    @classmethod
    def default_version(cls) -> str:
        """``$DDS_AGRIBALYSE_VERSION`` when set, else the latest release."""
        return os.environ.get(cls.ENV_VAR, "").strip() or cls.LATEST

    @classmethod
    def versions(cls) -> tuple[str, ...]:
        return tuple(sorted(cls.KNOWN))


AgribalyseRelease.KNOWN = MappingProxyType(
    {
        "3.2": AgribalyseRelease(
            version="3.2",
            ecoinvent_version="3.9.1",
            full_csv_name="AGB32_final.CSV",
            csv_stem="AGB32",
            biosphere_flowmap_name="agribalyse-3.2-ecoinvent-3.10-biosphere.json",
            curated_overrides_name="curated_overrides.json",
            bw_project_name="agribalyse-ef31",
            simapro_form_matching="resolver",
            self_loop_rule="per_row",
            canonical_biosphere_db=False,
            reference_synthese_name="AGRIBALYSE3.2_reference_synthese_raw.parquet",
            reference_indicator_column=13,
            reference_delivery_column=8,
        ),
        "4.0": AgribalyseRelease(
            version="4.0",
            ecoinvent_version="3.11",
            full_csv_name="AGB40_WO_EI.CSV",
            csv_stem="AGB40",
            biosphere_flowmap_name="agribalyse-4.0-ecoinvent-biosphere.json",
            curated_overrides_name="agribalyse-4.0-curated-overrides.json",
            bw_project_name="agribalyse-4.0-ef31",
            simapro_form_matching="decomposition",
            self_loop_rule="netted_pair",
            canonical_biosphere_db=True,
            reference_synthese_name="AGRIBALYSE4.0_reference_synthese_raw.parquet",
            reference_indicator_column=11,
            reference_delivery_column=7,
        ),
    }
)
