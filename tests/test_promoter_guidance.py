import re
from pathlib import Path

from cbioportal_mcp import server

COMMENTS_SQL = Path(__file__).parent.parent / "sql" / "1-add-column-comments.sql"


def _promoter_section() -> str:
    guide = server._load_resource("mutation-frequency-guide.md")
    section = guide.split("## Promoter and Non-Coding Mutation Questions", 1)[1]
    return section.split("\n## ", 1)[0]


def _column_comment(column: str) -> str:
    sql = COMMENTS_SQL.read_text(encoding="utf-8")
    match = re.search(
        rf"ALTER TABLE genomic_event_derived MODIFY COLUMN {column}\s+COMMENT '((?:[^']|'')*)';",
        sql,
    )
    assert match, f"no comment for genomic_event_derived.{column}"
    return match.group(1).replace("''", "'")


def test_promoter_section_names_the_real_encoding():
    section = _promoter_section()

    assert "mutation_variant = 'Promoter'" in section
    assert "5''Flank" in section
    assert "promoter-specific profile" not in section


def test_promoter_section_sql_does_not_lower_an_integer_column():
    for block in re.findall(r"```sql\n(.*?)```", _promoter_section(), re.S):
        assert "genetic_profile_id" not in block


def test_promoter_recipe_restricts_the_denominator_to_promoter_studies():
    blocks = re.findall(r"```sql\n(.*?)```", _promoter_section(), re.S)
    recipe = next(b for b in blocks if "profiled_samples" in b)

    sample_scope = recipe.split("sample_cancer_type AS (", 1)[1].split("),", 1)[0]
    assert "promoter_studies" in sample_scope
    assert "mutation_variant = 'Promoter'" in recipe.split("altered AS (", 1)[1]


def test_promoter_section_warns_against_wes_cohorts_and_na_rows():
    section = _promoter_section()

    assert "pan_cancer_tcga" in section
    assert "mutation_type = 'NA'" in section


def test_mutation_column_comments_describe_promoter_and_na_rows():
    variant = _column_comment("mutation_variant")
    mutation_type = _column_comment("mutation_type")

    assert "p.V600E" not in variant
    assert '"Promoter"' in variant
    assert "5'Flank" in mutation_type
    for comment in (variant, mutation_type):
        assert "CNA and SV rows" in comment
