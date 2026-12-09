"""Germ-cell guide discovery and patient-level cohort selection."""

import re
import sqlite3

from cbioportal_mcp import server


def test_germ_cell_guide_is_discoverable_and_readable(monkeypatch):
    guide = server.get_study_guide.fn.__wrapped__("GCT_MSK_2016")
    assert guide.startswith("# Germ Cell Tumors")
    assert guide == server.read_guide.fn.__wrapped__("cbioportal://study-guide/gct_msk_2016")
    assert "gct_msk_2016" in server.list_study_guides.fn.__wrapped__()
    monkeypatch.setattr(
        server,
        "_filter_studies",
        lambda *args: [{"cancer_study_identifier": "gct_msk_2016", "name": "Germ Cell Tumors"}],
    )
    assert server.list_studies.fn.__wrapped__(search="germ cell")[0]["has_guide"]


def test_mediastinal_query_counts_patients_by_overall_histology():
    """Execute the guide's portable SQL with duplicates and misleading specimens."""
    guide = server._load_study_guide("gct_msk_2016")
    (query,) = re.findall(r"```sql\n(.*?)```", guide, re.S)
    db = sqlite3.connect(":memory:")
    db.execute(
        "CREATE TABLE clinical_data_derived (cancer_study_identifier TEXT, "
        "patient_unique_id TEXT, attribute_name TEXT, attribute_value TEXT)"
    )
    rows = [
        ("a", "PRIMARY_SITE", "Mediastinum"),
        ("a", "PRIMARY_SITE", "Mediastinum"),  # two specimens, one patient
        ("a", "OVERALL_PATIENT_HISTOLOGY", "SEM"),
        ("b", "PRIMARY_SITE", "Mediastinum"),
        ("b", "OVERALL_PATIENT_HISTOLOGY", "NSGCT"),
        ("b", "ONCOTREE_CODE", "SEM"),  # specimen label must not override overall
        ("c", "PRIMARY_SITE", "Testis"),
        ("c", "METASTATIC_SITE", "Mediastinum (LN)"),
        ("c", "OVERALL_PATIENT_HISTOLOGY", "SEM"),
        ("d", "PRIMARY_SITE", "mediastinum"),  # missing histology stays visible
    ]
    db.executemany(
        "INSERT INTO clinical_data_derived VALUES (?, ?, ?, ?)",
        [("gct_msk_2016", *row) for row in rows]
        + [("other_study", "d", "OVERALL_PATIENT_HISTOLOGY", "SEM")],
    )
    assert dict(db.execute(query)) == {"SEM": 1, "NSGCT": 1, "Unknown": 1}
    db.close()
