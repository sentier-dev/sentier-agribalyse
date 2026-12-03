"""Real-CSV smoke: the AGB 4.0 export parses end-to-end (M1 acceptance).

Needs ``source/AGB40_WO_EI.CSV`` (143 MB, gitignored — see BOOTSTRAP.md);
skipped when absent. Opt-in via ``pytest -m slow`` — the cold parse takes
~3 minutes (a warm ``cache/importer_cache.pkl`` makes re-runs fast).

Reference counts from the 2026-10-20 EVEA export (SimaPro 10.3,
"Selection (23382)"; WO file derived by scripts/derive_40_wo_from_w_ei.py):
every one of the 23,382 selected LCIs yields exactly one product node. The
archived 2026-07-30 export gives 23,373 products / 23,978 process nodes.
"""

from __future__ import annotations

import importlib
import sys
from collections import Counter

import pytest

from config import Settings
from transforms.importer import SimaProImporter

_EXPECTED_PRODUCTS = 23_382
_EXPECTED_PROCESS_NODES = (
    23_989  # 21,565 process + 1,817 readonly + 607 multifunctional (export 2026-10-20)
)

pytestmark = [pytest.mark.integration, pytest.mark.slow]


@pytest.fixture(scope="module")
def _real_bw_simapro_csv():
    """Swap the session-wide parser stubs for the real packages.

    ``tests/conftest.py`` installs permissive stubs before anything imports
    the packages: ``bw_simapro_csv`` (whose ``SimaProCSV`` is baked into
    ``transforms.sp_csv_parser`` at import time) and ``multifunctional``
    (lazily imported inside ``SimaProCSV.to_brightway``). This fixture
    reinstates the real modules for the duration of the module and restores
    the stubs afterwards.
    """
    import transforms.sp_csv_parser as sp_csv_parser

    # Order matters: real ``multifunctional`` imports real ``bw2data``
    # submodules, so the stubs (flat modules, not packages) must all be
    # evicted — including their fake ``pkg.sub`` entries — before importing.
    _SWAP = (
        "bw2data",
        "bw2io",
        "multifunctional",
        "randonneur",
        "randonneur_data",
        "bw_simapro_csv",
    )
    stubbed = {}
    for name in _SWAP:
        for key in [k for k in sys.modules if k == name or k.startswith(f"{name}.")]:
            stubbed[key] = sys.modules.pop(key)
    for name in ("bw2data", "randonneur", "multifunctional", "bw_simapro_csv"):
        importlib.import_module(name)

    stub_class = sp_csv_parser.SimaProCSV
    if "bw_simapro_csv" in stubbed:
        sp_csv_parser.SimaProCSV = sys.modules["bw_simapro_csv"].SimaProCSV
    yield
    # Drop whatever real modules got imported, then reinstate every stub.
    for name in _SWAP:
        for key in [k for k in sys.modules if k == name or k.startswith(f"{name}.")]:
            del sys.modules[key]
    sys.modules.update(stubbed)
    if "bw_simapro_csv" in stubbed:
        sp_csv_parser.SimaProCSV = stub_class


@pytest.fixture(scope="module")
def parsed(_real_bw_simapro_csv):
    settings = Settings()
    if not settings.paths.agribalyse_csv.exists():
        pytest.skip("source/AGB40_WO_EI.CSV not present; see BOOTSTRAP.md")
    return SimaProImporter(settings=settings).load()


class TestAgb40CsvSmoke:
    def test_database_name_is_agribalyse_4_0(self, parsed):
        assert parsed.db_name == "agribalyse-4.0"

    def test_every_selected_lci_yields_one_product_node(self, parsed):
        by_type = Counter(node.get("type") for node in parsed.data)
        assert by_type["product"] == _EXPECTED_PRODUCTS

    def test_process_node_count_matches_export(self, parsed):
        n_products = sum(1 for node in parsed.data if node.get("type") == "product")
        assert len(parsed.data) - n_products == _EXPECTED_PROCESS_NODES

    def test_exchanges_are_present_at_scale(self, parsed):
        n_exchanges = sum(len(node.get("exchanges", [])) for node in parsed.data)
        assert (
            n_exchanges > 560_000
        )  # 568k since the 2026-10-20 export (EVEA replaced 12 aggregated soybean copies by unit processes)

    def test_ciqual_products_survive_parsing(self, parsed):
        ciqual = [
            node
            for node in parsed.data
            if node.get("type") == "product" and "Ciqual code" in (node.get("name") or "")
        ]
        # 2,525 distinct CIQUAL codes in the export; consumer-stage variants
        # can share a code, so assert on the node count floor.
        assert len(ciqual) >= 2_490
