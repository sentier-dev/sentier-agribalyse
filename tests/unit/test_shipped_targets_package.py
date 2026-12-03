"""The shipped SimaPro-name to ecoinvent-activity targets hold names only."""

from __future__ import annotations

import json

import pytest

from config import Paths

PATH = Paths().ademe_technosphere_targets_json

pytestmark = pytest.mark.skipif(not PATH.exists(), reason="targets package not present")


@pytest.fixture(scope="module")
def package() -> dict:
    return json.loads(PATH.read_text(encoding="utf-8"))


def test_entries_hold_a_name_and_an_activity_identity_only(package):
    assert package["replace"]
    for entry in package["replace"]:
        assert set(entry) <= {"source", "target", "forced"}
        assert set(entry["source"]) == {"name"}
        assert set(entry["target"]) == {"name", "reference product", "location"}


def test_the_package_is_not_stamped_as_licensed_data(package):
    assert package["licenses"][0]["name"] == "CC-BY-4.0"
    text = PATH.read_text(encoding="utf-8")
    assert "W_EI" not in text and "W/EI" not in text
    assert "ecoquery" not in text.lower()


def test_the_forced_geographies_are_present(package):
    assert sum(1 for entry in package["replace"] if entry.get("forced")) > 0
