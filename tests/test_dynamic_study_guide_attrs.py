"""The generated study guide counts patient-level attributes in patients."""

from cbioportal_mcp import server


def _fake_select(query, *, query_label, max_rows=None):
    rows = {
        "study_guide.study_info": [
            {"cancer_study_identifier": "ov_x", "name": "Ovarian X", "description": "", "type_of_cancer_id": "hgsoc"}
        ],
        "study_guide.attrs": [
            {"attribute_name": "OS_MONTHS", "level": "patient", "coverage": 492},
            {"attribute_name": "SAMPLE_TYPE", "level": "sample", "coverage": 489},
        ],
    }
    return rows.get(query_label, [])


def test_patient_attributes_report_patient_coverage(monkeypatch):
    captured = []

    def spy(query, *, query_label, max_rows=None):
        captured.append((query_label, query))
        return _fake_select(query, query_label=query_label, max_rows=max_rows)

    monkeypatch.setattr(server, "run_select_query", spy)
    monkeypatch.setattr(server, "_load_study_guide", lambda _study_id: None)
    server._clear_study_guide_cache()
    try:
        text = server._study_guide_text("ov_x")
    finally:
        server._clear_study_guide_cache()

    assert "| OS_MONTHS | patient | 492 patients |" in text
    assert "| SAMPLE_TYPE | sample | 489 samples |" in text
    (attrs_sql,) = [q for label, q in captured if label == "study_guide.attrs"]
    assert "uniqExact(patient_unique_id)" in attrs_sql
