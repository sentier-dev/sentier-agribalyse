"""EVEA's AGRIBALYSE 4.0 results by product ship with the repository.

The Δ vs EVEA view of the dashboard is built from this sheet, so a clone
without it shows an empty view.
"""

from __future__ import annotations

import pandas as pd
import pytest

from config import Paths
from reporting.evea_reference import Evea40ReferenceScores

PATH = Paths().evea_40_synthese_xlsx


@pytest.fixture(scope="module")
def scores() -> pd.DataFrame:
    return Evea40ReferenceScores(path=PATH).read()


def test_the_sheet_is_in_the_repository():
    assert PATH.exists()


def test_it_holds_every_food_once_with_the_19_indicators(scores):
    assert len(scores) == 2452
    assert scores["Code AGB"].is_unique
    computed = [c for c in scores.columns if c.startswith("computed_")]
    assert len(computed) == 19
    assert scores[computed].notna().all().all()
