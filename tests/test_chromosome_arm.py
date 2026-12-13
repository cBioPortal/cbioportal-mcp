"""Sample-level chromosome arm counts. SQL tests use the opt-in ClickHouse server."""

import uuid

import pytest
from fastmcp import Client
from test_domain_tools_equivalence import URL, _client

from cbioportal_mcp import domain_tools, server
from cbioportal_mcp.result_format import table_to_records

counts = domain_tools.get_chromosome_arm_counts.fn.__wrapped__


@pytest.mark.parametrize(
    "args",
    [
        ("s'", "12p"),
        ("s", "23q"),
        ("s", "12p_status"),
        ("s", "12p", " "),
        ("s", "12p", "A'"),
        ("s", "12p", None, []),
        ("s", "12p", None, ["SEM'"]),
        ("s", "12p", None, ["SEM"] * 101),
    ],
)
def test_validation_precedes_sql(monkeypatch, args):
    monkeypatch.setattr(server, "run_select_query", lambda *a, **kw: pytest.fail("unexpected SQL"))
    assert "error_message" in counts(*args)


def test_hidden_study_unavailable_feature_and_ambiguous_profiles(monkeypatch):
    rows = []
    monkeypatch.setattr(server, "run_select_query", lambda *a, **kw: rows)
    assert counts("s", "12p") == {"error_message": server._study_not_in_deployment_message("s")}
    rows.append({"study_id": "s", "profiles": []})
    result = counts("s", "12p")
    assert result["available"] is False and result["rows"] == []
    rows[0]["profiles"] = ["s_a", "s_b"]
    assert "Multiple profiles" in counts("s", "12p")["error_message"]


DDL = {
    "cancer_study": "cancer_study_identifier String",
    "genetic_profile": """
        cancer_study_identifier String, stable_id String,
        generic_assay_type Nullable(String), datatype String, patient_level Nullable(Int32)""",
    "generic_assay_profile_entity_derived": """
        cancer_study_identifier String, profile_stable_id String, entity_stable_id String""",
    "sample_derived": "cancer_study_identifier String, sample_unique_id String",
    "clinical_data_derived": """
        cancer_study_identifier String, sample_unique_id String, attribute_name String,
        attribute_value String, type String""",
    "generic_assay_data_derived": """
        profile_stable_id String, profile_type String, entity_stable_id String,
        sample_unique_id String, value String,
        generic_assay_type String DEFAULT 'ARMLEVEL_CNA',
        datatype String DEFAULT 'CATEGORICAL', patient_level Int32 DEFAULT 0,
        cancer_study_identifier String ALIAS substring(
            profile_stable_id, 1, length(profile_stable_id) - length(profile_type) - 1)""",
}


@pytest.fixture
def assay(monkeypatch):
    if not URL:
        pytest.skip("CBIOPORTAL_MCP_TEST_CLICKHOUSE_URL not set")
    admin = _client()
    name = "mcp_arm_" + uuid.uuid4().hex[:10]
    admin.command(f"CREATE DATABASE {name}")
    try:
        db = _client(database=name)
        for table, columns in DDL.items():
            db.command(f"CREATE TABLE {table} ({columns}) ENGINE = Memory")
        db.command("INSERT INTO cancer_study VALUES ('s'), ('s_other')")
        db.command(
            """INSERT INTO genetic_profile VALUES
            ('s','s_arm','ARMLEVEL_CNA','CATEGORICAL',0),
            ('s','s_patient','ARMLEVEL_CNA','CATEGORICAL',1),
            ('s_other','s_other_arm','ARMLEVEL_CNA','CATEGORICAL',0)"""
        )
        db.command(
            """INSERT INTO generic_assay_profile_entity_derived VALUES
            ('s','s_arm','12p_status'),('s','s_patient','12p_status'),
            ('s_other','s_other_arm','12p_status')"""
        )
        db.command(
            """INSERT INTO sample_derived VALUES
            ('s','a'),('s','a'),('s','b'),('s','c'),('s','d'),('s','e'),('s','f'),('s_other','g')"""
        )
        db.command(
            """INSERT INTO clinical_data_derived VALUES
            ('s','a','PRIMARY_SITE',' Mediastinum ','sample'),
            ('s','b','PRIMARY_SITE','mediastinum','sample'),
            ('s','c','PRIMARY_SITE','Mediastinum','sample'),
            ('s','d','PRIMARY_SITE','Mediastinum','sample'),
            ('s','e','PRIMARY_SITE','Mediastinum','patient'),
            ('s','f','METASTATIC_SITE','Mediastinum','sample'),
            ('s_other','f','PRIMARY_SITE','Mediastinum','sample'),
            ('s','a','ONCOTREE_CODE','SEM','sample'),
            ('s','b','ONCOTREE_CODE','SEM','sample'),
            ('s','c','ONCOTREE_CODE','MGCT','sample'),
            ('s','d','ONCOTREE_CODE','NSGCT','sample')"""
        )
        db.command(
            """INSERT INTO generic_assay_data_derived
            (profile_stable_id, profile_type, entity_stable_id, sample_unique_id, value) VALUES
            ('s_arm','arm','12p_status','a','Gain'),('s_arm','arm','12p_status','a','Gain'),
            ('s_arm','arm','12p_status','c','Loss'),('s_arm','arm','12p_status','d','Unchanged'),
            ('s_arm','arm','12p_status','e','NA'),('s_arm','arm','12p_status','f','Gain'),
            ('s_arm','arm','12q_status','b','Gain'),('s_other_arm','arm','12p_status','b','Gain')"""
        )

        def run(query, **kwargs):
            r = db.query(query)
            return server.zip_select_query_result(
                {"columns": r.column_names, "rows": r.result_rows}
            )

        monkeypatch.setattr(server, "run_select_query", run)
        yield db
    finally:
        admin.command(f"DROP DATABASE {name} SYNC")


def test_counts_and_filters(assay):
    def row(*args):
        result = counts("S", "12p", *args)
        assert result["available"] and result["profile"] == "s_arm", result
        assert "isochromosome" in result["note"]
        return table_to_records(result)[0]

    assert row() == dict(samples=6, measured=4, gain=2, loss=1, unchanged=1, missing=2)
    assert row("Mediastinum") == dict(samples=4, measured=3, gain=1, loss=1, unchanged=1, missing=1)
    assert row("Mediastinum", ["sem"]) == dict(
        samples=2, measured=1, gain=1, loss=0, unchanged=0, missing=1
    )
    assert row(None, ["NSGCT", "MGCT"])["samples"] == 2
    assert row("Other Site")["samples"] == 0
    assert counts("s", "12q")["available"] is False
    assay.command("TRUNCATE TABLE clinical_data_derived")
    assert "PRIMARY_SITE" in counts("s", "12p", "Lung")["error_message"]


@pytest.mark.parametrize("value", ["Loss", "Unexpected"])
def test_conflicting_or_unknown_call_is_not_missing(assay, value):
    assay.command(
        f"""INSERT INTO generic_assay_data_derived
        (profile_stable_id,profile_type,entity_stable_id,sample_unique_id,value)
        VALUES ('s_arm','arm','12p_status','a','{value}')"""
    )
    assert "Conflicting" in counts("s", "12p")["error_message"]


@pytest.mark.asyncio
async def test_arm_tool_over_mcp(assay):
    async with Client(server.mcp) as client:
        reply = await client.call_tool(
            "get_chromosome_arm_counts",
            {
                "study_id": "s",
                "arm": "12p",
                "primary_site": "Mediastinum",
                "oncotree_codes": ["SEM"],
            },
        )
    assert table_to_records(reply.structured_content) == [
        dict(samples=2, measured=1, gain=1, loss=0, unchanged=0, missing=1)
    ]


def test_qc_unavailable_preserves_counts(assay):
    assay.command(
        """INSERT INTO clinical_data_derived VALUES
        ('s','a','FACETS_QC','Pass','patient'), ('s_other','a','FACETS_QC','Fail','sample'),
        ('s','b','FACETS_QC','NA','sample')"""
    )
    original = counts("s", "12p")
    assert "facets_qc" not in original
    result = counts("s", "12p", include_facets_qc=True)
    assert result["facets_qc"] == {"available": False, "rows": []}
    assert table_to_records(result) == table_to_records(original)


def test_qc_groups_do_not_filter_or_multiply_calls(assay):
    assay.command(
        """INSERT INTO clinical_data_derived VALUES
        ('s','a','FACETS_QC',' Pass ','sample'), ('s','a','FACETS_QC','TRUE','sample'),
        ('s','a','FACETS_QC','Fail','patient'), ('s','b','FACETS_QC','Fail','sample'),
        ('s','c','FACETS_QC','false','sample'), ('s','d','FACETS_QC','N/A','sample'),
        ('s_other','d','FACETS_QC','Pass','sample'), ('s','e','FACETS_QC','pending','sample'),
        ('s','f','FACETS_QC','Fail','sample'), ('s','f','FACETS_QC','Pass','sample')"""
    )
    result = counts("s", "12p", "Mediastinum", include_facets_qc=True)
    assert table_to_records(result) == table_to_records(counts("s", "12p", "Mediastinum"))
    assert result["facets_qc"]["available"]
    groups = {r["status"]: r for r in result["facets_qc"]["rows"]}
    assert set(groups) == {"pass", "fail", "missing"}
    assert groups["pass"]["samples"] == groups["pass"]["gain"] == 1
    assert groups["fail"] == dict(
        status="fail", samples=2, measured=1, gain=0, loss=1, unchanged=0, missing=1
    )
    assert groups["missing"]["unchanged"] == 1
    all_rows = counts("s", "12p", include_facets_qc=True)["facets_qc"]["rows"]
    assert {r["status"] for r in all_rows} == {"pass", "fail", "missing", "conflict", "unknown"}
    assert sum(r["samples"] for r in all_rows) == 6
    empty = counts("s", "12p", "No match", include_facets_qc=True)
    assert table_to_records(empty)[0]["samples"] == 0
    assert empty["facets_qc"] == {"available": True, "rows": []}


@pytest.mark.asyncio
async def test_qc_over_mcp(assay):
    assay.command("INSERT INTO clinical_data_derived VALUES ('s','a','FACETS_QC','Fail','sample')")
    async with Client(server.mcp) as client:
        reply = await client.call_tool(
            "get_chromosome_arm_counts",
            dict(study_id="s", arm="12p", oncotree_codes=["SEM"], include_facets_qc=True),
        )
    result = reply.structured_content
    assert table_to_records(result)[0]["samples"] == 2
    assert [(r["status"], r["measured"]) for r in result["facets_qc"]["rows"]] == [
        ("fail", 1),
        ("missing", 0),
    ]
