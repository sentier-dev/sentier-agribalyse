"""Each release is compared with ADEME's published results of that release.

Reads the committed sheets under ``source/``: ADEME's results by food for
AGRIBALYSE 3.2 and for 4.0 (released 2 December 2026). The two sheets do not
have the same columns, so these tests pin both the file and the layout.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd
import pytest

from config.paths import Paths
from pipelines.backtest import AdemeSyntheseLayout, AdemeSyntheseLayoutError, BacktestPipeline
from tests.fixtures.builders import make_settings

SOURCE = Path(__file__).resolve().parents[2] / "source"


def _settings(tmp_path: Path, version: str):
    ecoinvent = {"3.2": "3.9.1", "4.0": "3.11"}[version]
    (tmp_path / "source").mkdir(exist_ok=True)
    name = f"AGRIBALYSE{version}_reference_synthese_raw.parquet"
    shutil.copy(SOURCE / name, tmp_path / "source" / name)
    return make_settings(
        tmp_path,
        agribalyse_version=version,
        ecoinvent_version=ecoinvent,
        biosphere_db_name=f"ecoinvent-{ecoinvent}-biosphere",
        paths=Paths(package_root=tmp_path, agribalyse_version=version),
    )


def _cell(version: str, code_agb: str, column: int) -> float:
    sheet = pd.read_parquet(SOURCE / f"AGRIBALYSE{version}_reference_synthese_raw.parquet")
    rows = sheet[sheet["0"] == code_agb]
    assert len(rows) == 1, f"{code_agb} appears {len(rows)} times in the {version} sheet"
    return float(rows.iloc[0, column])


def test_agribalyse_4_0_is_compared_with_ademe_4_0(tmp_path):
    settings = _settings(tmp_path, "4.0")
    assert settings.paths.ademe_reference_synthese_raw.name == (
        "AGRIBALYSE4.0_reference_synthese_raw.parquet"
    )
    df = BacktestPipeline(settings)._load_ademe_reference()

    # ADEME's 4.0 release has 2,452 foods; the "emballage corrigé" twins are dropped.
    assert 2400 < len(df) <= 2452
    row = df[df["Code AGB"] == "12112"].iloc[0]  # Abondance, the first food of the sheet
    assert row["Nom du Produit"] == "Abondance"
    assert row["Storage"] == "Glacé"
    # climate change opens the indicators at column 11; its three parts are 27-29
    assert row["ademe_climate change"] == _cell("4.0", "12112", 11)
    assert row["ademe_ozone depletion"] == _cell("4.0", "12112", 12)
    assert row["ademe_water use"] == _cell("4.0", "12112", 24)
    assert row["ademe_climate change: biogenic"] == _cell("4.0", "12112", 27)
    assert row["ademe_climate change: land use and land use change"] == _cell("4.0", "12112", 29)


def test_agribalyse_3_2_still_reads_its_own_sheet(tmp_path):
    settings = _settings(tmp_path, "3.2")
    df = BacktestPipeline(settings)._load_ademe_reference()

    assert 2400 < len(df) <= 2458
    code = df["Code AGB"].iloc[0]
    row = df.iloc[0]
    assert row["ademe_climate change"] == _cell("3.2", code, 13)
    assert row["ademe_climate change: land use and land use change"] == _cell("3.2", code, 31)


@pytest.mark.parametrize(
    ("version", "wrong_first_indicator"),
    [("4.0", 13), ("3.2", 11)],
)
def test_a_sheet_read_with_another_release_layout_is_refused(version, wrong_first_indicator):
    path = SOURCE / f"AGRIBALYSE{version}_reference_synthese_raw.parquet"
    sheet = pd.read_parquet(path)
    with pytest.raises(AdemeSyntheseLayoutError):
        AdemeSyntheseLayout(first_indicator=wrong_first_indicator, n_indicators=19).check(
            sheet, path
        )


@pytest.mark.parametrize(("version", "first_indicator"), [("3.2", 13), ("4.0", 11)])
def test_each_committed_sheet_has_its_indicators_where_its_release_says(version, first_indicator):
    path = SOURCE / f"AGRIBALYSE{version}_reference_synthese_raw.parquet"
    AdemeSyntheseLayout(first_indicator=first_indicator, n_indicators=19).check(
        pd.read_parquet(path), path
    )
