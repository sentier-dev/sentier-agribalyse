"""Integration tests: parameter editing against a real AGB 4.0-derived CSV.

``tests/fixtures/agb_mini_params.csv`` is the authentic AGB 4.0 export
header (SimaPro 10.2, CSV format 9.0.0) plus two real processes extracted
verbatim from ``source/AGB40_WO_EI.CSV`` (Etalab-licensed ADEME data):

* ``TraiEVEA000064241300196`` — "Mushroom, canned, drained, at supermarket",
  single product; inputs ``Packaging_Weight`` (0.138), ``Transport_km_retail``
  (150), ``Factor_Losses_at_retail`` (0.005) and eight ``DQI_*``; calculated
  ``quantity_at_retail_kg = 1/(1-Factor_Losses_at_retail)``; the lorry
  transport amount is ``Transport_km_retail*(quantity_at_retail_kg+Packaging_Weight)``.
* ``EI3CQUNI000089459900200`` — mackerel pre-processing, TWO products
  (multifunctional): input ``yield_fishpreprocessing_kg`` (0.65), calculated
  ``fish_losses_kg = (1/yield_fishpreprocessing_kg)-1``.

Parsing through the real ``bw_simapro_csv`` pins: extraction lifts the
process-local definitions and mirrors them onto multifunctional children;
re-evaluation with no overrides reproduces the baked amounts; an override
cascades through the calculated parameter into the exchange amounts.
"""

from __future__ import annotations

from io import StringIO
from pathlib import Path

import pytest

from transforms.parameter_extraction import ProcessParameterExtractor
from transforms.parameter_overrides import ParameterOverride
from transforms.parameter_reevaluator import (
    CalculatedParameterOverrideError,
    ParameterReevaluator,
)

FIXTURE = Path(__file__).parents[1] / "fixtures" / "agb_mini_params.csv"
MUSHROOM = "TraiEVEA000064241300196"
MACKEREL = "EI3CQUNI000089459900200"
Q_RETAIL = 1 / (1 - 0.005)  # quantity_at_retail_kg baseline
TRANSPORT_BASELINE = 150 * (Q_RETAIL + 0.138)


@pytest.fixture(scope="module")
def real_bw_simapro_csv():
    """Swap the session-wide ``bw_simapro_csv`` stub for the real package.

    ``tests/fixtures/bw_stubs.py`` installs a permissive stub before any
    test imports; this suite is the one place that needs the genuine
    parser. Restored on teardown so the unit suite stays hermetic.
    """
    import importlib
    import sys

    # The real parse pulls a chain of stubbed packages
    # (bw_simapro_csv → multifunctional → bw2data ...), so evict every
    # ``_dds_test_stub``-marked module, not just the parser.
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
        root = key.split(".")[0]
        if root in {s.split(".")[0] for s in saved}:
            del sys.modules[key]
    sys.modules.update(saved)


@pytest.fixture(scope="module")
def parsed(real_bw_simapro_csv):
    spcsv = real_bw_simapro_csv.SimaProCSV(
        path_or_stream=StringIO(FIXTURE.read_text(encoding="latin-1")),
        database_name="agb-test",
        stderr_logs=False,
        write_logs=False,
    )
    bw = spcsv.to_brightway(separate_products=True, shorten_names=True)
    processes = list(bw["processes"])
    data = processes + list(bw["products"])
    parameters = ProcessParameterExtractor().extract(spcsv, bw_processes=processes)
    return data, parameters


def _process(data: list[dict], code: str) -> dict:
    return next(ds for ds in data if ds.get("code") == code)


@pytest.mark.integration
class TestExtraction:
    def test_extracts_input_and_calculated_definitions(self, parsed):
        _, parameters = parsed
        mushroom = [row for row in parameters if row["process_code"] == MUSHROOM]
        assert {row["kind"] for row in mushroom} == {"input", "calculated"}
        by_original = {row["original_name"]: row for row in mushroom}
        assert by_original["Packaging_Weight"]["amount"] == pytest.approx(0.138)
        assert by_original["Transport_km_retail"]["amount"] == pytest.approx(150)
        assert by_original["Factor_Losses_at_retail"]["amount"] == pytest.approx(0.005)
        assert by_original["quantity_at_retail_kg"]["kind"] == "calculated"
        assert (
            by_original["Factor_Losses_at_retail"]["name"]
            in by_original["quantity_at_retail_kg"]["formula"]
        )

    def test_parent_codes_join_on_identifier(self, parsed):
        """Every 4.0 process carries a Process identifier, so parents are
        keyed by it (no uuid4 fallback for these two blocks)."""
        _, parameters = parsed
        parents = {row["process_code"] for row in parameters if not row.get("mf_parent_code")}
        assert {MUSHROOM, MACKEREL} <= parents

    def test_multifunctional_children_get_mirrored_rows(self, parsed):
        data, parameters = parsed
        children = [
            ds
            for ds in data
            if ds.get("mf_parent_key") is not None and str(ds["mf_parent_key"][1]) == MACKEREL
        ]
        assert children, "the 2-product mackerel block should yield readonly_process children"
        child_codes = {ds["code"] for ds in children}
        mirrored = {
            row["process_code"] for row in parameters if row.get("mf_parent_code") == MACKEREL
        }
        assert child_codes <= mirrored

    def test_exchange_formulas_survive_the_parse(self, parsed):
        data, _ = parsed
        with_formula = [e for e in _process(data, MUSHROOM)["exchanges"] if e.get("formula")]
        # mushroom input (quantity_at_retail_kg) + lorry transport
        assert len(with_formula) == 2


@pytest.mark.integration
class TestReevaluationEquivalence:
    def test_no_overrides_reproduces_baked_amounts(self, parsed):
        data, parameters = parsed
        result = ParameterReevaluator(parameters=parameters).reevaluate(data, [])
        assert result.changes == ()

    def test_unchanged_value_reproduces_baked_amounts(self, parsed):
        """Overriding with the ORIGINAL value must change nothing — the
        engine is bit-equivalent to the machinery that baked the amounts."""
        data, parameters = parsed
        result = ParameterReevaluator(parameters=parameters).reevaluate(
            data, [ParameterOverride("Packaging_Weight", "*", 0.138)]
        )
        assert result.changes == ()


@pytest.mark.integration
class TestOverrideEffect:
    def test_packaging_weight_override_reaches_transport(self, parsed):
        data, parameters = parsed
        result = ParameterReevaluator(parameters=parameters).reevaluate(
            data, [ParameterOverride("Packaging_Weight", MUSHROOM, 0.03)]
        )
        by_name = {c.exchange_name: c for c in result.changes}
        transport = next(v for k, v in by_name.items() if "lorry" in k.lower())
        assert transport.new_amount == pytest.approx(150 * (Q_RETAIL + 0.03))
        baseline = next(
            e
            for e in _process(data, MUSHROOM)["exchanges"]
            if "lorry" in str(e.get("name", "")).lower()
        )
        assert baseline["amount"] == pytest.approx(TRANSPORT_BASELINE)

    def test_losses_override_cascades_through_calculated_parameter(self, parsed):
        data, parameters = parsed
        result = ParameterReevaluator(parameters=parameters).reevaluate(
            data, [ParameterOverride("Factor_Losses_at_retail", "*", 0.1)]
        )
        by_name = {c.exchange_name: c for c in result.changes}
        mushroom_in = next(v for k, v in by_name.items() if "at distribution" in k)
        assert mushroom_in.new_amount == pytest.approx(1 / 0.9)
        transport = next(v for k, v in by_name.items() if "lorry" in k.lower())
        assert transport.new_amount == pytest.approx(150 * (1 / 0.9 + 0.138))

    def test_dqi_override_warns_and_changes_nothing(self, parsed):
        data, parameters = parsed
        result = ParameterReevaluator(parameters=parameters).reevaluate(
            data, [ParameterOverride("DQI_P_Retail_water_energy_transport", "*", 5.0)]
        )
        assert result.changes == ()
        assert any("no score effect" in w for w in result.warnings)

    def test_calculated_parameter_is_refused(self, parsed):
        data, parameters = parsed
        with pytest.raises(CalculatedParameterOverrideError):
            ParameterReevaluator(parameters=parameters).reevaluate(
                data, [ParameterOverride("quantity_at_retail_kg", "*", 2.0)]
            )
