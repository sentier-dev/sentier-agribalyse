from bw_export.export_labels import ExportLabels
from config import Settings


def test_from_default_settings_is_the_40_system():
    labels = ExportLabels.from_settings(Settings())
    assert labels.agribalyse_version == "4.0"
    assert labels.ecoinvent_version == "3.11"
    assert labels.ef_version == "3.1"
    assert labels.system == "Agribalyse 4.0 x ecoinvent 3.11 x EF v3.1"
    assert labels.project_name == "agribalyse-4.0-ef31"


def test_follows_settings_overrides():
    labels = ExportLabels.from_settings(Settings(ecoinvent_version="3.12"))
    assert labels.ecoinvent_version == "3.12"
    assert "ecoinvent 3.12" in labels.system
    assert labels.project_name == "agribalyse-4.0-ef31"


def test_database_names_derive_from_project_name():
    labels = ExportLabels.from_settings(Settings())
    assert labels.activities_db == "agribalyse-4.0-ef31"
    assert labels.biosphere_db == "agribalyse-4.0-ef31-biosphere"
    assert labels.correction_db == "agribalyse-4.0-ef31-correction"


def test_manifest_fields():
    labels = ExportLabels.from_settings(Settings())
    assert labels.manifest_fields() == {
        "agribalyse_version": "4.0",
        "ecoinvent_version": "3.11",
        "ef_version": "3.1",
        "project_name": "agribalyse-4.0-ef31",
    }
