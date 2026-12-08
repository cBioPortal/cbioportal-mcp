"""CNA coverage views against a real ClickHouse started in Docker.

genetic_profile carries cancer_study_identifier (sql/8), so the three-way
join in cna_panel_gene_coverage must alias its outputs or ClickHouse exposes
them as `stgp.cancer_study_identifier` and filters on the view fail.

    uv run pytest tests/test_cna_coverage_views_live.py

CBIOPORTAL_MCP_STUDY_AUTHZ_IMAGE overrides the image (default
clickhouse/clickhouse-server:26.6, the production version).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest
from clickhouse_container import ContainerStartError, clickhouse_container

IMAGE = os.getenv("CBIOPORTAL_MCP_STUDY_AUTHZ_IMAGE", "clickhouse/clickhouse-server:26.6")
SQL = Path(__file__).resolve().parent.parent / "sql" / "4-mutation-frequency-views.sql"
VIEWS = ("cna_panel_gene_coverage", "cna_wes_coverage")


def _docker_ok() -> bool:
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


pytestmark = pytest.mark.skipif(not _docker_ok(), reason="Docker is not available")


def _view_ddl(name: str) -> str:
    text = SQL.read_text(encoding="utf-8")
    match = re.search(rf"CREATE VIEW {name} .*?;", text, re.S)
    assert match, name
    return match.group(0).rstrip(";")


@pytest.fixture(scope="module")
def client():
    import clickhouse_connect

    name = f"cbioportal-mcp-cna-cov-{uuid.uuid4().hex[:8]}"
    try:
        with clickhouse_container(name, IMAGE) as port:
            deadline = time.time() + 60
            while True:
                try:
                    c = clickhouse_connect.get_client(
                        host="127.0.0.1", port=port, username="admin", password="admin"
                    )
                    c.command("SELECT 1")
                    break
                except Exception:
                    if time.time() > deadline:
                        raise
                    time.sleep(1)
            for ddl in (
                "CREATE TABLE sample_to_gene_panel_derived (sample_unique_id String,"
                " alteration_type LowCardinality(String), gene_panel_id LowCardinality(String),"
                " cancer_study_identifier LowCardinality(String),"
                " genetic_profile_id LowCardinality(String)) ENGINE = MergeTree ORDER BY tuple()",
                "CREATE TABLE genetic_profile (stable_id String, datatype String,"
                " cancer_study_identifier LowCardinality(String))"
                " ENGINE = MergeTree ORDER BY tuple()",
                "CREATE TABLE gene_panel_to_gene_derived (gene_panel_id LowCardinality(String),"
                " gene String) ENGINE = MergeTree ORDER BY tuple()",
                "INSERT INTO sample_to_gene_panel_derived VALUES"
                " ('s1_A', 'COPY_NUMBER_ALTERATION', 'P1', 's1', 's1_cna'),"
                " ('s1_B', 'COPY_NUMBER_ALTERATION', 'WES', 's1', 's1_cna'),"
                " ('s1_A', 'COPY_NUMBER_ALTERATION', 'P1', 's1', 's1_log2CNA'),"
                " ('s2_C', 'COPY_NUMBER_ALTERATION', 'P1', 's2', 's2_cna')",
                "INSERT INTO genetic_profile VALUES ('s1_cna', 'DISCRETE', 's1'),"
                " ('s1_log2CNA', 'LOG2-VALUE', 's1'), ('s2_cna', 'DISCRETE', 's2')",
                "INSERT INTO gene_panel_to_gene_derived VALUES ('P1', 'KEAP1'), ('P1', 'TP53')",
                *(_view_ddl(v) for v in VIEWS),
            ):
                c.command(ddl)
            yield c
    except ContainerStartError as e:
        pytest.skip(str(e)[:200])


def test_panel_view_columns_are_unqualified(client):
    cols = client.query("SELECT * FROM cna_panel_gene_coverage LIMIT 0").column_names
    assert list(cols) == [
        "sample_unique_id",
        "cancer_study_identifier",
        "hugo_gene_symbol",
        "gene_panel_id",
    ]


def test_panel_view_filters_by_study_and_gene(client):
    rows = client.query(
        "SELECT sample_unique_id, gene_panel_id FROM cna_panel_gene_coverage"
        " WHERE cancer_study_identifier = 's1' AND hugo_gene_symbol = 'KEAP1'"
    ).result_rows
    assert rows == [("s1_A", "P1")]


def test_wes_view_filters_by_study(client):
    rows = client.query(
        "SELECT sample_unique_id FROM cna_wes_coverage WHERE cancer_study_identifier = 's1'"
    ).result_rows
    assert rows == [("s1_B",)]
