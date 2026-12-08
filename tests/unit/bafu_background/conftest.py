"""Toy system shared by the BAFU-background tests.

Activities, in matrix order:
0 e1  ecoinvent, 2 kg CO2 direct
1 e2  ecoinvent, 1 kg CO2 direct, takes 0.5 e1
2 a1  agribalyse, 3 kg CO2 direct, takes 2 e2
3 a2  agribalyse, takes 1 a1 and 4 e1
4 a3  agribalyse, 5 kg CO2 direct, no input
"""

from __future__ import annotations

import numpy as np
import openpyxl
import pandas as pd
import pytest
from scipy import sparse as sp

from bafu_background import AgbSystem, LinearSolver

FOREGROUND = "agribalyse-4.0"
ECOINVENT = "ecoinvent-3.11-cutoff"


@pytest.fixture
def toy_system() -> AgbSystem:
    activities = pd.DataFrame(
        {
            "col_id": [10, 11, 12, 13, 14],
            "database": [ECOINVENT, ECOINVENT, FOREGROUND, FOREGROUND, FOREGROUND],
            "code": ["e1", "e2", "a1", "a2", "a3"],
            "name": ["steel production", "market for steel", "Wheat at farm", "Bread", "Salt"],
            "unit": ["kilogram", "kilogram", "kilogram", "kilogram", "kilogram"],
            "location": ["RER", "GLO", "", "", ""],
            "reference_product": [
                "steel",
                "steel",
                "Wheat, at farm {FR} U",
                "Bread {FR} U",
                "Salt {FR} U",
            ],
        }
    )
    technosphere = np.eye(5)
    technosphere[0, 1] = -0.5
    technosphere[1, 2] = -2.0
    technosphere[2, 3] = -1.0
    technosphere[0, 3] = -4.0
    biosphere = np.array([[2.0, 1.0, 3.0, 0.0, 5.0]])
    return AgbSystem(
        activities=activities,
        technosphere=sp.csc_matrix(technosphere),
        biosphere=sp.csr_matrix(biosphere),
        bioflow_ids=np.array([100]),
        foreground_database=FOREGROUND,
        solver=LinearSolver(),
    )


@pytest.fixture
def co2() -> np.ndarray:
    return np.array([[1.0]])


@pytest.fixture
def workbooks(tmp_path):
    non_agri = openpyxl.Workbook()
    sheet = non_agri.active
    sheet.append(["Ecoinvent datasets in AGB4.0", None, "Mapping BAFU"])
    sheet.append(
        [
            "name",
            "Unit EI",
            "Activity_name BAFU",
            "Unit BAFU",
            "Tech",
            "Geography",
            "Grade Geo",
            "factor",
            "Unit zolca",
            "Conversion factor",
        ]
    )
    sheet.append(
        [
            "Steel {RER}| production | Cut-off, S - Copied from Ecoinvent U",
            "kilogram",
            "Steel, at plant",
            "kg",
            3,
            "RER",
            2.5,
            1,
            "kg",
            None,
        ]
    )
    sheet.append(
        [
            "Ammonium nitrate {RER}| production | Cut-off, S - Copied from Ecoinvent U",
            "kilogram",
            "Ammonium nitrate, as N",
            "kg",
            3,
            "RER",
            3,
            2.86,
            "kg",
            2.86,
        ]
    )
    sheet.append(
        [
            "Fish oil {GLO}| market for | Cut-off, S - Copied from Ecoinvent U",
            "kilogram",
            "Dummy",
            None,
            0,
            None,
            None,
            None,
            None,
            None,
        ]
    )
    non_agri_path = tmp_path / "non_agri.xlsx"
    non_agri.save(non_agri_path)

    agri = openpyxl.Workbook()
    sheet = agri.active
    sheet.append(
        [
            "Nom Simapro",
            "Code brightway",
            "Database",
            "Dataset name",
            "Quality",
            "Location (BAFU)",
            "Unit EI",
            "Unit AGB",
            "Conversion factor",
            "Comment",
        ]
    )
    sheet.append(
        [
            "Almond {US}| almond production | Cut-off, U - Adapted from Ecoinvent U",
            "agribalyse-4.0::X1",
            "Agribalyse 4.0",
            "Almond, at farm {FR} U",
            3,
            None,
            "kg",
            "kg",
            None,
            None,
        ]
    )
    sheet.append(
        [
            "Palm oil {MY}| mill | Cut-off, U - Copied from Ecoinvent U",
            "ecoinvent-3.11-cutoff::abc",
            "BAFU",
            "Palm oil, at oil mill",
            2,
            "MY",
            "kg",
            "kg",
            None,
            None,
        ]
    )
    sheet.append(
        [
            "Tea {CN}| tea production | Cut-off, U",
            None,
            None,
            "Dummy",
            0,
            None,
            "kg",
            None,
            None,
            None,
        ]
    )
    sheet.append(
        [
            "Soybean {BR}| production | Cut-off, U",
            "kilogram",
            "Agribalyse 4.0",
            "Soybean, at farm {FR} U",
            1,
            None,
            "kg",
            "kg",
            None,
            None,
        ]
    )
    sheet.append(
        [
            "Mango seedling {BR}| production | Cut-off, U",
            "agribalyse-4.0::X2",
            "Agribalyse 4.0",
            "Mango, plantation {BR} U",
            3,
            None,
            "p",
            "m2",
            5.3333,
            "53333 seedlings per hectare",
        ]
    )
    agri_path = tmp_path / "agri.xlsx"
    agri.save(agri_path)
    return non_agri_path, agri_path
