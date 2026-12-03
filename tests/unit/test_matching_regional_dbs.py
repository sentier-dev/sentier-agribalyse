"""Unit tests for ``matching.regional_dbs.RegionalBiosphereDbs``.

The predicate replaces the six hardcoded
``{"ecoinvent-3.9.1-biosphere", "biosphere3"}`` allowlists that silently
disabled the regional water machinery when the pipeline moved to
ecoinvent 3.11 (n_unsupported_db=11,445, n_rewritten=0 in the first 4.0
link runs).
"""

from __future__ import annotations

import pytest

from matching.regional_dbs import RegionalBiosphereDbs


class TestRegionalBiosphereDbs:
    @pytest.mark.parametrize(
        "db",
        [
            "biosphere3",
            "ecoinvent-3.9.1-biosphere",
            "ecoinvent-3.10-biosphere",
            "ecoinvent-3.11-biosphere",
        ],
    )
    def test_accepts_regional_capable_databases(self, db):
        assert RegionalBiosphereDbs.contains(db)

    @pytest.mark.parametrize(
        "db",
        [
            "ef",
            "agribalyse-4.0",
            "ecoinvent-3.11-cutoff",
            "ecoinvent-biosphere",
            "biosphere3-extra",
            "",
            None,
        ],
    )
    def test_rejects_everything_else(self, db):
        assert not RegionalBiosphereDbs.contains(db)
