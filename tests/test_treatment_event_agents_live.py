"""treatment_event_agents built by a real ClickHouse started in Docker.

Studies name the agent key differently (AGENT or THERAPEUTIC_AGENT); the table
must hold both, paired with the type recorded on the same event.

    uv run pytest tests/test_treatment_event_agents_live.py

CBIOPORTAL_MCP_STUDY_AUTHZ_IMAGE overrides the image.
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
SQL = Path(__file__).resolve().parent.parent / "sql" / "7-clinical-views.sql"


def _docker_ok() -> bool:
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


pytestmark = pytest.mark.skipif(not _docker_ok(), reason="Docker is not available")


def _table_ddl() -> str:
    match = re.search(
        r"CREATE TABLE treatment_event_agents.*?;", SQL.read_text(encoding="utf-8"), re.S
    )
    assert match
    return match.group(0).rstrip(";")


@pytest.fixture(scope="module")
def rows():
    import clickhouse_connect

    name = f"cbioportal-mcp-agents-{uuid.uuid4().hex[:8]}"
    try:
        with clickhouse_container(name, IMAGE) as port:
            deadline = time.time() + 60
            while True:
                try:
                    client = clickhouse_connect.get_client(
                        host="127.0.0.1", port=port, username="admin", password="admin"
                    )
                    client.command("SELECT 1")
                    break
                except Exception:
                    if time.time() > deadline:
                        raise
                    time.sleep(1)
            for ddl in (
                "CREATE TABLE cancer_study (cancer_study_id Int64,"
                " cancer_study_identifier Nullable(String)) ENGINE = MergeTree ORDER BY tuple()",
                "CREATE TABLE patient (internal_id Int64, stable_id Nullable(String),"
                " cancer_study_id Int64) ENGINE = MergeTree ORDER BY tuple()",
                "CREATE TABLE clinical_event (clinical_event_id Int64, patient_id Int64,"
                " start_date Int32, event_type String) ENGINE = MergeTree ORDER BY tuple()",
                "CREATE TABLE clinical_event_data (clinical_event_id Int64, key String,"
                " value String) ENGINE = MergeTree ORDER BY tuple()",
                "INSERT INTO cancer_study VALUES (1, 'pancan'), (2, 'gdc')",
                "INSERT INTO patient VALUES (1, 'A', 1), (2, 'A', 2)",
                "INSERT INTO clinical_event VALUES (10, 1, 5, 'TREATMENT'),"
                " (20, 2, 7, 'Treatment'), (21, 2, 9, 'Treatment'), (22, 2, 9, 'Diagnosis')",
                "INSERT INTO clinical_event_data VALUES"
                " (10, 'AGENT', 'Carboplatin'), (10, 'TREATMENT_TYPE', 'Chemotherapy'),"
                " (20, 'THERAPEUTIC_AGENT', 'Cisplatin'), (20, 'TREATMENT_TYPE', 'Chemotherapy'),"
                " (21, 'TREATMENT_TYPE', 'Surgery, NOS'),"
                " (22, 'THERAPEUTIC_AGENT', 'ignored')",
                _table_ddl(),
            ):
                client.command(ddl)
            yield client.query(
                "SELECT patient_unique_id, start_date, agent, treatment_type"
                " FROM treatment_event_agents ORDER BY clinical_event_id"
            ).result_rows
    except ContainerStartError as e:
        pytest.skip(str(e)[:200])


def test_both_agent_keys_are_read_and_events_without_an_agent_are_left_out(rows):
    assert rows == [
        ("pancan_A", 5, "Carboplatin", "Chemotherapy"),
        ("gdc_A", 7, "Cisplatin", "Chemotherapy"),
    ]
