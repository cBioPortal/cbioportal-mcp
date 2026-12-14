"""Measured zeroes are results; unknown genes and unmeasured groups are not.

Uses the same opt-in scratch ClickHouse as the domain-equivalence suite.
Inputs are synthetic; the zero groups mirror issue #260's counting trap.
"""

import os
import uuid
from pathlib import Path

import aggregate_fixture as fx
import pytest
from test_domain_tools_equivalence import _apply, _client, _load, _point_tools_at, _rows

from cbioportal_mcp import domain_tools, server
from cbioportal_mcp.result_format import table_to_records

URL = os.getenv("CBIOPORTAL_MCP_TEST_CLICKHOUSE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="CBIOPORTAL_MCP_TEST_CLICKHOUSE_URL not set")
SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
NSGCT = "Non-Seminomatous Germ Cell Tumor"
EXPECTED = {NSGCT: (0, 86), "Ocular Melanoma": (0, 80), "Boundary": (1, 50)}
ALTERATIONS = ["mutation", "amplification", "deep_deletion", "structural_variant", "any"]


def _fixture():
    tables = {name: [] for name in fx.INSERT_COLUMNS}
    tables["gene"] = [(7157, "TP53"), (55732, "C1orf112"), (5728, "PTEN")]
    tables["cancer_study"] = [(1, "zero_study", "Synthetic zero groups")]
    tables["cancer_study_query_preferences"] = [("zero_test", "zero_study", "synthetic")]
    tables["gene_panel_to_gene_derived"] = [
        ("TEST_PANEL", "TP53"),
        ("TEST_PANEL", "C1orf112"),
        ("OTHER_PANEL", "PTEN"),
    ]
    types = [
        ("MUTATION_EXTENDED", "MAF"),
        ("COPY_NUMBER_ALTERATION", "DISCRETE"),
        ("STRUCTURAL_VARIANT", "SV"),
    ]
    for n, (kind, datatype) in enumerate(types):
        tables["genetic_profile"].append((n + 1, "profile" + str(n), 1, kind, datatype))
    for group_n, (group, size) in enumerate(
        [
            (NSGCT, 86),
            ("Ocular Melanoma", 80),
            ("Boundary", 50),
            ("Below minimum", 49),
            ("Unmeasured", 60),
        ]
    ):
        for i in range(size):
            sid = f"g{group_n}s{i}"
            pid = f"g{group_n}p{i // 2}"
            tables["sample_derived"].append((sid, pid, "zero_study"))
            tables["clinical_data_derived"].append(
                (group_n * 1000 + i, sid, pid, "CANCER_TYPE", group, "zero_study", "sample")
            )
            panel = (
                "OTHER_PANEL"
                if group == "Unmeasured"
                else "TEST_PANEL" if group == "Boundary" else "WES"
            )
            for n, (kind, _) in enumerate(types):
                tables["sample_to_gene_panel_derived"].append(
                    (sid, kind, panel, "zero_study", "profile" + str(n))
                )
                # Duplicate coverage must not inflate the WES denominators.
                if group == NSGCT:
                    tables["sample_to_gene_panel_derived"].append(
                        (sid, kind, "TEST_PANEL", "zero_study", "profile" + str(n))
                    )
            if group == "Boundary" and i == 0:
                for vtype, cna in [
                    ("mutation", None),
                    ("cna", 2),
                    ("cna", -2),
                    ("structural_variant", None),
                ]:
                    event = (
                        sid,
                        "TP53",
                        7157,
                        panel,
                        "zero_study",
                        "profile0",
                        vtype,
                        "SOMATIC",
                        cna,
                        pid,
                        False,
                    )
                    tables["genomic_event_derived"].extend([event, event])
            if group == NSGCT and i == 0:
                for vtype, status, cna, off_panel in [
                    ("mutation", "UNCALLED", None, False),
                    ("structural_variant", "UNCALLED", None, False),
                    ("mutation", "SOMATIC", None, True),
                    ("cna", "NA", 1, False),
                ]:
                    tables["genomic_event_derived"].append(
                        (
                            sid,
                            "TP53",
                            7157,
                            panel,
                            "zero_study",
                            "profile0",
                            vtype,
                            status,
                            cna,
                            pid,
                            off_panel,
                        )
                    )
    # Continuous measurements alone must neither dilute an existing group
    # nor lift a 49-sample group past the threshold. Cover panel and WES.
    tables["genetic_profile"].append((4, "log2", 1, "COPY_NUMBER_ALTERATION", "LOG2-VALUE"))
    groups = ["Boundary", "Below minimum"] + ["Continuous only"] * 50
    for i, group in enumerate(groups):
        sid = f"log{i}"
        tables["sample_derived"].append((sid, sid, "zero_study"))
        tables["clinical_data_derived"].append(
            (5000 + i, sid, sid, "CANCER_TYPE", group, "zero_study", "sample")
        )
        tables["sample_to_gene_panel_derived"].append(
            (sid, "COPY_NUMBER_ALTERATION", "TEST_PANEL" if i % 2 else "WES", "zero_study", "log2")
        )
    return tables


@pytest.fixture(scope="module")
def zero_ch():
    admin = _client()
    db = "mcp_zero_" + uuid.uuid4().hex[:10]
    admin.command(f"CREATE DATABASE {db}")
    client = _client(database=db)
    try:
        tables = _fixture()
        preferences = tables.pop("cancer_study_query_preferences")
        _load(client, tables)
        _apply(client, SQL_DIR / "3-add-cancer-study-query-preferences.sql")
        _apply(client, SQL_DIR / "4-mutation-frequency-views.sql")
        client.insert(
            "cancer_study_query_preferences",
            preferences,
            column_names=["preference_name", "cancer_study_identifier", "notes"],
        )
        yield client
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {db}")


def _counts(rows):
    return {r["cancer_type"]: (r["altered_samples"], r["profiled_samples"]) for r in rows}


@pytest.mark.parametrize(
    "call",
    [
        "gene_mutation_frequency_by_cancer_type(preference='zero_test', gene='TP53')",
        "gene_mutation_frequency_in_study(study='zero_study', gene='TP53')",
        "gene_mutation_frequency_in_studies(studies=['zero_study'], gene='TP53')",
    ],
)
@pytest.mark.parametrize("join_use_nulls", [0, 1])
def test_mutation_views_keep_zeroes_and_the_sample_minimum(zero_ch, call, join_use_nulls):
    rows = _rows(zero_ch, f"SELECT * FROM {call} SETTINGS join_use_nulls={join_use_nulls}")
    assert _counts(rows) == EXPECTED
    assert {r["cancer_type"]: r["frequency_pct"] for r in rows} == {
        NSGCT: 0.0,
        "Ocular Melanoma": 0.0,
        "Boundary": 2.0,
    }


@pytest.mark.parametrize("alteration", ALTERATIONS)
def test_tools_and_general_recipe_keep_measured_zeroes(zero_ch, monkeypatch, alteration):
    _point_tools_at(zero_ch, monkeypatch)
    out = domain_tools.get_gene_frequency_by_cancer_type.fn.__wrapped__(
        "TP53", alteration, 100, "zero_test"
    )
    rows = table_to_records(out)
    assert _counts(rows) == EXPECTED
    assert len(rows) == len(EXPECTED)  # no extra uppercase/lowercase candidate rows
    assert "note" not in out and out["gene"] == "TP53"
    assert rows[0]["cancer_type"] == "Boundary"  # positive frequency sorts before zeroes
    if alteration != "any":
        recipe = _rows(
            zero_ch,
            "SELECT * FROM gene_alteration_frequency_by_cancer_type("
            f"preference='zero_test', gene='TP53', alteration='{alteration}')",
        )
        assert _counts(recipe) == EXPECTED


@pytest.mark.parametrize("gene", ["NOT_A_REAL_GENE_260", "C1ORF112"])
def test_all_direct_recipe_scopes_reject_nonexistent_symbols(zero_ch, gene):
    calls = [
        f"gene_mutation_frequency_by_cancer_type(preference='zero_test', gene='{gene}')",
        f"gene_mutation_frequency_in_study(study='zero_study', gene='{gene}')",
        f"gene_mutation_frequency_in_studies(studies=['zero_study'], gene='{gene}')",
    ]
    calls += [
        "gene_alteration_frequency_by_cancer_type("
        f"preference='zero_test', gene='{gene}', alteration='{alt}')"
        for alt in ALTERATIONS[:-1]
    ]
    for call in calls:
        assert _rows(zero_ch, "SELECT * FROM " + call) == [], call


@pytest.mark.parametrize("alteration", ALTERATIONS)
def test_unknown_gene_note_and_mixed_case_candidates(zero_ch, monkeypatch, alteration):
    _point_tools_at(zero_ch, monkeypatch)
    unknown = domain_tools.get_gene_frequency_by_cancer_type.fn.__wrapped__(
        "NOT_A_REAL_GENE_260", alteration, 100, "zero_test"
    )
    assert table_to_records(unknown) == []
    assert "Check the gene symbol" in unknown["note"]
    valid = domain_tools.get_gene_frequency_by_cancer_type.fn.__wrapped__(
        "C1orf112", alteration, 100, "zero_test"
    )
    rows = table_to_records(valid)
    assert _counts(rows) == {ct: (0, n) for ct, (_, n) in EXPECTED.items()}
    assert len(rows) == len(EXPECTED) and valid["gene"] == "C1orf112"
    assert "note" not in valid


def test_expanded_guide_query_matches_recipe(zero_ch):
    import re

    guide = server._load_resource("mutation-frequency-guide.md")
    sql = next(
        q
        for q in re.findall(r"```sql\n(.*?)```", guide, re.S)
        if "WITH cohort AS" in q and "sample_cancer_type AS" in q
    )
    sql = sql.replace("'pan_cancer_tcga'", "'zero_test'")
    assert _counts(_rows(zero_ch, sql.strip().removesuffix(";"))) == EXPECTED


@pytest.mark.parametrize("join_use_nulls", [0, 1])
def test_any_route_zero_fills_only_real_gene_candidates(zero_ch, join_use_nulls):
    sql = domain_tools.build_frequency_by_cancer_type_live_sql(
        ("NOT_A_REAL_GENE_260", "TP53", "C1orf112", "C1ORF112"), "any", "zero_test", 100
    )
    rows = _rows(zero_ch, sql + f" SETTINGS join_use_nulls={join_use_nulls}")
    assert len(rows) == 2 * len(EXPECTED)
    assert {r["hugo_gene_symbol"] for r in rows} == {"TP53", "C1orf112"}
    assert _counts([r for r in rows if r["hugo_gene_symbol"] == "TP53"]) == EXPECTED
    assert all(r["altered_samples"] == 0 for r in rows if r["hugo_gene_symbol"] == "C1orf112")


@pytest.mark.parametrize("alteration", ALTERATIONS)
def test_valid_but_never_altered_gene_uses_its_own_coverage(zero_ch, monkeypatch, alteration):
    _point_tools_at(zero_ch, monkeypatch)
    out = domain_tools.get_gene_frequency_by_cancer_type.fn.__wrapped__(
        "PTEN", alteration, 100, "zero_test"
    )
    assert _counts(table_to_records(out)) == {
        NSGCT: (0, 86),
        "Ocular Melanoma": (0, 80),
        "Unmeasured": (0, 60),
    }
