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
