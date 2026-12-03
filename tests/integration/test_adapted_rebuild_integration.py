"""Recipe → SimaPro block → real ``bw_simapro_csv`` parse → ``AdaptedRebuilder``.

The rebuilder finds a recipe's placeholder lines by their line number in
the parsed block. That only holds if the renderer's line count and the
parser's agree, which is what this test pins, on the authentic export
header of ``tests/fixtures/agb_mini_params.csv``.
"""

from __future__ import annotations

import importlib
import json
import sys
from io import StringIO
from pathlib import Path

import pandas as pd
import pytest

from matching.ecoinvent_catalog import EcoinventActivityRef, EcoinventCatalog
from tests.fixtures.builders import FakeSimaProImporter
from transforms import (
    ActivityIdentity,
    AdaptedBlockRenderer,
    AdaptedRebuilder,
    AdaptedRecipe,
    AdaptedRecipes,
    Repoint,
    SimaproBlockReader,
    SourceRow,
)

FIXTURE = Path(__file__).parents[1] / "fixtures" / "agb_mini_params.csv"
EI = "ecoinvent-3.9.1-cutoff"
BIO = "ecoinvent-3.9.1-biosphere"
SOY = "Soybean {BR-GO}| soybean production | Cut-off, U - Adapted from Ecoinvent U"
POWER = "electricity, medium voltage"
POWER_FR = "Electricity, medium voltage {FR}| market for | Cut-off, S - Copied from Ecoinvent U"
POWER_BR = ActivityIdentity(f"market for {POWER}", POWER, "BR")

RECIPE = AdaptedRecipe(
    name=SOY,
    identifier="AGBADAPTED0001",
    category_type="material",
    section="Products",
    product=(SOY, "kg", "1", "100", "not defined", "Others\\Adapted"),
    source=ActivityIdentity("soybean production", "soybean", "BR-GO"),
    remove=(SourceRow(flow="chlor-soil"),),
    repoint=(
        Repoint(
            row=SourceRow(activity=POWER_BR), section="Electricity/heat", to=POWER_FR, unit="kWh"
        ),
        Repoint(
            row=SourceRow(flow="co2-air"),
            section="Emissions to air",
            to="Carbon dioxide, biogenic",
            unit="kg",
            subcompartment="high. pop.",
            copy=True,
        ),
    ),
    lines=(
        ("Materials/fuels", (("Compost {FR}| composting | Cut-off, U", "kg", "0,7"),)),
        ("Emissions to soil", (("Chlorpyrifos", "agricultural", "kg", "3,0E-5"),)),
    ),
)


@pytest.fixture(scope="module")
def real_bw_simapro_csv():
    """Swap the session-wide ``bw_simapro_csv`` stub for the real package."""
    saved = {
        k: v
        for k, v in sys.modules.items()
        if getattr(v, "_dds_test_stub", False)
        or getattr(sys.modules.get(k.split(".")[0]), "_dds_test_stub", False)
    }
    for key in list(saved):
        del sys.modules[key]
    real = importlib.import_module("bw_simapro_csv")
    yield real
    for key in list(sys.modules):
        if key.split(".")[0] in {s.split(".")[0] for s in saved}:
            del sys.modules[key]
    sys.modules.update(saved)


def _parse(real_bw_simapro_csv, database: str) -> list[dict]:
    raw = FIXTURE.read_bytes()
    newline = "\r\n" if b"\r\n" in raw[:4096] else "\n"
    blocks = AdaptedBlockRenderer(newline=newline).render(AdaptedRecipes(recipes=(RECIPE,)))
    end = SimaproBlockReader().end_of_last_block(raw)
    text = (raw[:end] + blocks + raw[end:]).decode("latin-1")
    spcsv = real_bw_simapro_csv.SimaProCSV(
        path_or_stream=StringIO(text), database_name=database, stderr_logs=False, write_logs=False
    )
    bw = spcsv.to_brightway(separate_products=True, shorten_names=True)
    return list(bw["processes"]) + list(bw["products"])


@pytest.fixture
def rebuilt(settings, real_bw_simapro_csv) -> dict:
    paths = settings.paths
    rows = [
        ("soy-go", EI, "soy-go", 1.0, "production"),
        ("soy-go", EI, "urea", 0.02, "technosphere"),
        ("soy-go", EI, "power-br", 0.5, "technosphere"),
        ("soy-go", BIO, "co2-air", 0.3, "biosphere"),
        ("soy-go", BIO, "chlor-soil", 0.0202, "biosphere"),
    ]
    pd.DataFrame(
        [
            {
                "output_database": EI,
                "output_code": out,
                "input_database": db,
                "input_code": code,
                "amount": amount,
                "type": kind,
            }
            for out, db, code, amount, kind in rows
        ]
    ).to_parquet(paths.ecoinvent_exchanges_parquet)
    paths.edge_label_corrections_json.write_text(json.dumps({"replace": []}))
    AdaptedRecipes(recipes=(RECIPE,)).dump(paths.adapted_processes_json)
    catalog = EcoinventCatalog(
        db_names=(EI,),
        activities=tuple(
            EcoinventActivityRef(
                db=EI, code=code, name=name, unit=unit, location=loc, reference_product=product
            )
            for code, name, loc, product, unit in (
                ("soy-go", "soybean production", "BR-GO", "soybean", "kilogram"),
                ("urea", "market for urea", "GLO", "urea", "kilogram"),
                ("power-br", f"market for {POWER}", "BR", POWER, "kilowatt hour"),
            )
        ),
    )
    sp = FakeSimaProImporter(data=_parse(real_bw_simapro_csv, settings.resolved_agribalyse_db_name))

    AdaptedRebuilder(settings=settings, catalog=catalog).apply(sp)

    return next(ds for ds in sp.data if ds.get("code") == "AGBADAPTED0001")


@pytest.mark.integration
class TestParsedRecipeBlock:
    def test_the_repointed_input_gets_ecoinvents_amount(self, rebuilt):
        (line,) = [e for e in rebuilt["exchanges"] if e.get("name") == POWER_FR]

        assert line["amount"] == pytest.approx(0.5)
        assert line["type"] == "technosphere"

    def test_the_copied_elementary_flow_gets_ecoinvents_amount(self, rebuilt):
        (line,) = [e for e in rebuilt["exchanges"] if e.get("name") == "Carbon dioxide, biogenic"]

        assert line["amount"] == pytest.approx(0.3)
        assert line["type"] == "biosphere"

    def test_ademe_lines_keep_their_own_amounts(self, rebuilt):
        amounts = {e.get("name"): e["amount"] for e in rebuilt["exchanges"] if "input" not in e}

        assert amounts["Compost {FR}| composting | Cut-off, U"] == pytest.approx(0.7)
        assert amounts["Chlorpyrifos"] == pytest.approx(3e-5)

    def test_unchanged_exchanges_are_taken_from_the_snapshot(self, rebuilt):
        taken = {
            tuple(e["input"]): e["amount"]
            for e in rebuilt["exchanges"]
            if "input" in e and e["type"] != "production"
        }

        assert taken == {(EI, "urea"): pytest.approx(0.02), (BIO, "co2-air"): pytest.approx(0.3)}
