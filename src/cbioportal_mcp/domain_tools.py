"""Purpose-built tools for the recurring gene-frequency / cohort-count questions.

Each tool answers one question template in a single call by running the
live SQL (including the sql/4-mutation-frequency-views.sql recipes) and reports
``source: "live"``.

run_select_query() only accepts a SQL string (mcp_clickhouse has no bind
parameters), so every value that reaches SQL goes through an allow-list
validator and then _sql_str(), which re-checks the value before quoting it.
Nothing user-supplied is interpolated any other way.
"""

import logging
import re

from cbioportal_mcp import result_format, server

logger = logging.getLogger(__name__)

ALTERATION_TYPES = ("any", "mutation", "amplification", "deep_deletion", "structural_variant")

# alteration_type -> sample_to_gene_panel_derived.alteration_type(s) that
# make a sample "profiled" for it. 'any' = profiled under at least one.
_PROFILE_TYPES = {
    "mutation": ("MUTATION_EXTENDED",),
    "amplification": ("COPY_NUMBER_ALTERATION",),
    "deep_deletion": ("COPY_NUMBER_ALTERATION",),
    "structural_variant": ("STRUCTURAL_VARIANT",),
    "any": ("MUTATION_EXTENDED", "COPY_NUMBER_ALTERATION", "STRUCTURAL_VARIANT"),
}

# Numerator filters on genomic_event_derived, the same in every sql/4 view:
# UNCALLED mutations and UNCALLED structural variants are not called
# events. 'any' = any of the four.
_EVENT_FILTERS = {
    "mutation": "(variant_type = 'mutation' AND mutation_status != 'UNCALLED')",
    "amplification": "(variant_type = 'cna' AND cna_alteration = 2)",
    "deep_deletion": "(variant_type = 'cna' AND cna_alteration = -2)",
    "structural_variant": "(variant_type = 'structural_variant' AND mutation_status != 'UNCALLED')",
}
_EVENT_FILTERS["any"] = "(" + " OR ".join(_EVENT_FILTERS.values()) + ")"

# Same threshold as the by-cancer-type recipe views.
MIN_PROFILED_SAMPLES = 50
MAX_TOP_N = 100

# HGNC symbols: letters, digits, '-', '.', '_' (e.g. NKX2-1, C1orf112).
VALID_GENE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
VALID_PREFERENCE_PATTERN = re.compile(r"^[a-z0-9_]{1,128}$")
# Every literal _sql_str() will quote: the union of the patterns above plus
# the fixed tokens in this module. No quote or backslash can get through.
_SAFE_LITERAL_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")

_PROVENANCE = (
    "numerator: distinct samples with the alteration (off-panel calls, UNCALLED "
    "mutations and UNCALLED SVs excluded); denominator: distinct samples profiled for "
    "this gene (gene on the sample's panel, or WES = all genes)"
)
_STUDY_PROVENANCE = _PROVENANCE + "; CNA denominator: discrete CNA profiles only"
_COHORT_PROVENANCE = _PROVENANCE + (
    "; CNA denominator: every copy-number profile incl. log2, as "
    "gene_alteration_frequency_by_cancer_type"
)


def _sql_str(value: str) -> str:
    """Quote an already-validated value as a ClickHouse string literal."""
    if not _SAFE_LITERAL_PATTERN.match(value):
        raise ValueError(f"refusing to quote unvalidated value {value!r}")
    return f"'{value}'"


def _sql_list(values) -> str:
    return "(" + ", ".join(_sql_str(v) for v in values) + ")"


def _validate_gene(gene: str) -> str:
    gene = (gene or "").strip()
    if not VALID_GENE_PATTERN.match(gene):
        raise ValueError(
            f"Invalid gene '{gene}'. Use a HUGO symbol such as TP53 "
            "(letters, digits, '-', '.', '_')."
        )
    return gene


def _gene_candidates(gene: str) -> tuple[str, ...]:
    """Exact symbol, plus its upper-case form ('tp53' -> TP53) when different.

    Not blindly upper-cased: some HGNC symbols contain lower case (C1orf112).
    """
    upper = gene.upper()
    return (gene,) if upper == gene else (gene, upper)


def _study_candidates(study_id: str) -> tuple[str, ...]:
    study_id = server._validate_study_id(study_id)
    lower = study_id.lower()
    return (study_id,) if lower == study_id else (study_id, lower)


def _validate_alteration_type(alteration_type: str, allowed=ALTERATION_TYPES) -> str:
    value = (alteration_type or "").strip().lower()
    if value not in allowed:
        raise ValueError(
            f"Invalid alteration_type '{alteration_type}'. Use one of: {', '.join(allowed)}."
        )
    return value


def _validate_preference(preference: str) -> str:
    if not VALID_PREFERENCE_PATTERN.match(preference or ""):
        raise ValueError(
            f"Invalid preference '{preference}'. Use a cancer_study_query_preferences "
            "preference_name such as pan_cancer_tcga."
        )
    return preference


def _clamp_top_n(top_n) -> int:
    return max(1, min(int(top_n), MAX_TOP_N))


def _study_profile_filter(profile_types, prefix: str = "") -> str:
    """sample_to_gene_panel_derived rows that make a sample profiled, single-study rules.

    Same as the {mutation,cna,sv}_*_coverage views: CNA rows count only for
    DISCRETE profiles (continuous log2 profiles share the alteration_type but
    carry no AMP / HOMDEL calls).
    """
    parts = []
    other = [t for t in profile_types if t != "COPY_NUMBER_ALTERATION"]
    if other:
        parts.append(f"{prefix}alteration_type IN {_sql_list(other)}")
    if "COPY_NUMBER_ALTERATION" in profile_types:
        parts.append(
            f"({prefix}alteration_type = 'COPY_NUMBER_ALTERATION' AND {prefix}genetic_profile_id "
            "IN (SELECT stable_id FROM genetic_profile WHERE datatype = 'DISCRETE'))"
        )
    return "(" + " OR ".join(parts) + ")"


def _frequency_pct(altered, profiled):
    """Exactly the recipes' ROUND(altered * 100.0 / profiled, 1).

    ClickHouse rounds a Float64 to N digits as nearbyint(x * 10^N) / 10^N:
    half-to-even on the SCALED double. Python's round(x, 1) rounds the exact
    binary value instead, and the two disagree at halves (1/2000: ClickHouse
    0.0, round() 0.1). Python's round(float) with no digits is also
    half-to-even, so this reproduces ClickHouse bit for bit.
    """
    if not profiled:
        return None
    return round(int(altered) * 100.0 / int(profiled) * 10) / 10


def _run_live(label: str, sql: str):
    """Run the live recipe SQL. Returns (rows, meta) for _finish()."""
    rows = server.run_select_query(sql, query_label=f"{label}.live")
    return rows, {"source": "live"}


# Row fields of each tool, in output order. In the compact result format
# (CBIOPORTAL_MCP_RESULT_FORMAT, default) "rows" becomes arrays aligned with
# "columns"; the values are the same either way.
FREQUENCY_COLUMNS = ("alteration_type", "altered_samples", "profiled_samples", "frequency_pct")
TOP_GENES_COLUMNS = ("hugo_gene_symbol", "altered_samples", "profiled_samples", "frequency_pct")
CANCER_TYPE_COLUMNS = ("cancer_type", "altered_samples", "profiled_samples", "frequency_pct")
PROFILED_COUNTS_COLUMNS = ("profile_type", "samples", "patients", "wes_samples")


def _finish(result: dict, meta: dict, columns) -> dict:
    if result_format.is_compact():
        table = result_format.records_to_table(result["rows"], columns)
        # "columns" goes where "rows" was, right before the rows it describes.
        result = {
            k: v for key, value in result.items()
            for k, v in (table.items() if key == "rows" else [(key, value)])
        }
    result["source"] = meta["source"]
    scope_note = server._public_only_note()
    if scope_note:
        result["study_scope_note"] = scope_note
    return result


# ---------------------------------------------------------------------------
# SQL builders (pure functions — unit-tested without a database)
# ---------------------------------------------------------------------------


def build_alteration_frequency_live_sql(genes, studies) -> str:
    """One wide row: altered_<type> / profiled_<profile type> for one gene in one study.

    Mirrors gene_mutation_frequency_in_study (COUNT(DISTINCT) over panel-with-gene
    UNION ALL WES) with the single-study CNA / SV rules of top_{cna,sv}_genes_in_study,
    without the CANCER_TYPE split. Always returns exactly one row, so an unaltered
    gene reports 0 / N.
    """
    s, g = _sql_list(studies), _sql_list(genes)
    f = _EVENT_FILTERS
    return f"""
        WITH
        events AS (
            SELECT sample_unique_id,
                   {f['mutation']} AS is_mutation,
                   {f['amplification']} AS is_amplification,
                   {f['deep_deletion']} AS is_deep_deletion,
                   {f['structural_variant']} AS is_structural_variant
            FROM genomic_event_derived
            WHERE cancer_study_identifier IN {s}
              AND hugo_gene_symbol IN {g}
              AND off_panel = 0
        ),
        profiled AS (
            SELECT stgp.sample_unique_id AS sample_unique_id,
                   stgp.alteration_type AS alteration_type
            FROM sample_to_gene_panel_derived stgp
            JOIN gene_panel_to_gene_derived ge ON stgp.gene_panel_id = ge.gene_panel_id
            WHERE stgp.cancer_study_identifier IN {s}
              AND stgp.gene_panel_id != 'WES'
              AND ge.gene IN {g}
              AND {_study_profile_filter(_PROFILE_TYPES["any"], "stgp.")}
            UNION ALL
            SELECT sample_unique_id, alteration_type
            FROM sample_to_gene_panel_derived
            WHERE cancer_study_identifier IN {s}
              AND gene_panel_id = 'WES'
              AND {_study_profile_filter(_PROFILE_TYPES["any"])}
        )
        SELECT *
        FROM (
            SELECT groupUniqArray(hugo_gene_symbol) AS matched_genes
            FROM gene WHERE hugo_gene_symbol IN {g}
        ) AS gene_match
        CROSS JOIN (
            SELECT groupUniqArray(cancer_study_identifier) AS matched_studies
            FROM cancer_study WHERE cancer_study_identifier IN {s}
        ) AS study_match
        CROSS JOIN (
            SELECT uniqExactIf(sample_unique_id, is_mutation) AS altered_mutation,
                   uniqExactIf(sample_unique_id, is_amplification) AS altered_amplification,
                   uniqExactIf(sample_unique_id, is_deep_deletion) AS altered_deep_deletion,
                   uniqExactIf(sample_unique_id, is_structural_variant)
                       AS altered_structural_variant,
                   uniqExactIf(sample_unique_id, is_mutation OR is_amplification
                       OR is_deep_deletion OR is_structural_variant) AS altered_any
            FROM events
        ) AS altered
        CROSS JOIN (
            SELECT uniqExactIf(sample_unique_id, alteration_type = 'MUTATION_EXTENDED')
                       AS profiled_MUTATION_EXTENDED,
                   uniqExactIf(sample_unique_id, alteration_type = 'COPY_NUMBER_ALTERATION')
                       AS profiled_COPY_NUMBER_ALTERATION,
                   uniqExactIf(sample_unique_id, alteration_type = 'STRUCTURAL_VARIANT')
                       AS profiled_STRUCTURAL_VARIANT,
                   uniqExact(sample_unique_id) AS profiled_ANY
            FROM profiled
        ) AS profiled_counts
    """


def _profiled_key(alteration_type: str) -> str:
    profile_types = _PROFILE_TYPES[alteration_type]
    return f"profiled_{'ANY' if len(profile_types) > 1 else profile_types[0]}"


def build_top_altered_genes_live_sql(studies, alteration_type, top_n) -> str:
    """Top-N like top_{mutated,cna,sv}_genes_in_study, for any alteration type.

    Denominator = WES samples + panel samples NOT also WES for these profile
    types — disjoint sets, so this equals the COUNT(DISTINCT) of the union
    (the top_*_genes_in_study views add the two without the NOT IN, and so
    count a sample that is both WES and on a panel twice).
    """
    s = _sql_list(studies)
    types = _PROFILE_TYPES[alteration_type]
    return f"""
        WITH
        altered AS (
            SELECT hugo_gene_symbol, COUNT(DISTINCT sample_unique_id) AS altered_samples
            FROM genomic_event_derived
            WHERE cancer_study_identifier IN {s}
              AND off_panel = 0
              AND {_EVENT_FILTERS[alteration_type]}
            GROUP BY hugo_gene_symbol
            ORDER BY altered_samples DESC, hugo_gene_symbol ASC
            LIMIT {int(top_n)}
        ),
        wes_samples AS (
            SELECT DISTINCT sample_unique_id
            FROM sample_to_gene_panel_derived
            WHERE cancer_study_identifier IN {s}
              AND gene_panel_id = 'WES'
              AND {_study_profile_filter(types)}
        ),
        panel_profiled AS (
            SELECT ge.gene AS hugo_gene_symbol,
                   COUNT(DISTINCT stgp.sample_unique_id) AS n
            FROM sample_to_gene_panel_derived stgp
            JOIN gene_panel_to_gene_derived ge ON stgp.gene_panel_id = ge.gene_panel_id
            WHERE stgp.cancer_study_identifier IN {s}
              AND stgp.gene_panel_id != 'WES'
              AND {_study_profile_filter(types, "stgp.")}
              AND stgp.sample_unique_id NOT IN (SELECT sample_unique_id FROM wes_samples)
              AND ge.gene IN (SELECT hugo_gene_symbol FROM altered)
            GROUP BY ge.gene
        )
        SELECT a.hugo_gene_symbol AS hugo_gene_symbol,
               a.altered_samples AS altered_samples,
               (SELECT count() FROM wes_samples) + COALESCE(p.n, 0) AS profiled_samples
        FROM altered a
        LEFT JOIN panel_profiled p ON a.hugo_gene_symbol = p.hugo_gene_symbol
        ORDER BY altered_samples DESC, hugo_gene_symbol ASC
    """


def build_frequency_by_cancer_type_live_sql(genes, alteration_type, preference, top_n) -> str:
    """The recipe view itself for the four concrete types; an equivalent union for 'any'."""
    order_limit = f"""
        ORDER BY altered_samples / profiled_samples DESC, altered_samples DESC, cancer_type ASC
        LIMIT {int(top_n)}
    """
    if alteration_type != "any":
        # One recipe call per candidate spelling; at most one matches a real gene.
        parts = [
            f"""
            SELECT cancer_type, {_sql_str(g)} AS hugo_gene_symbol,
                   altered_samples, profiled_samples
            FROM gene_alteration_frequency_by_cancer_type(
                preference={_sql_str(preference)}, gene={_sql_str(g)},
                alteration={_sql_str(alteration_type)})
            """
            for g in genes
        ]
        return "SELECT * FROM (" + " UNION ALL ".join(parts) + ")" + order_limit

    g = _sql_list(genes)
    types = _sql_list(_PROFILE_TYPES["any"])
    return f"""
        WITH
        cohort AS (
            SELECT cancer_study_identifier
            FROM cancer_study_query_preferences
            WHERE preference_name = {_sql_str(preference)}
        ),
        sample_cancer_type AS (
            SELECT cd.sample_unique_id AS sample_unique_id, cd.attribute_value AS cancer_type
            FROM clinical_data_derived cd
            JOIN cohort c USING (cancer_study_identifier)
            WHERE cd.attribute_name = 'CANCER_TYPE'
        ),
        altered AS (
            SELECT sct.cancer_type AS cancer_type, ged.hugo_gene_symbol AS hugo_gene_symbol,
                   COUNT(DISTINCT ged.sample_unique_id) AS altered_samples
            FROM genomic_event_derived ged
            JOIN cohort c USING (cancer_study_identifier)
            JOIN sample_cancer_type sct USING (sample_unique_id)
            WHERE ged.hugo_gene_symbol IN {g}
              AND ged.off_panel = 0
              AND {_EVENT_FILTERS['any']}
            GROUP BY sct.cancer_type, ged.hugo_gene_symbol
        ),
        profiled_samples_for_gene AS (
            SELECT stgp.sample_unique_id AS sample_unique_id,
                   stgp.cancer_study_identifier AS cancer_study_identifier,
                   ge.gene AS hugo_gene_symbol
            FROM sample_to_gene_panel_derived stgp
            JOIN gene_panel_to_gene_derived ge ON stgp.gene_panel_id = ge.gene_panel_id
            WHERE ge.gene IN {g}
              AND stgp.gene_panel_id != 'WES'
              AND stgp.alteration_type IN {types}
            UNION ALL
            SELECT w.sample_unique_id, w.cancer_study_identifier, x.hugo_gene_symbol
            FROM sample_to_gene_panel_derived w
            CROSS JOIN (SELECT arrayJoin([{", ".join(_sql_str(v) for v in genes)}])
                        AS hugo_gene_symbol) x
            WHERE w.gene_panel_id = 'WES'
              AND w.alteration_type IN {types}
        ),
        profiled AS (
            SELECT sct.cancer_type AS cancer_type, p.hugo_gene_symbol AS hugo_gene_symbol,
                   COUNT(DISTINCT p.sample_unique_id) AS profiled_samples
            FROM profiled_samples_for_gene p
            JOIN cohort c USING (cancer_study_identifier)
            JOIN sample_cancer_type sct USING (sample_unique_id)
            GROUP BY sct.cancer_type, p.hugo_gene_symbol
        )
        SELECT a.cancer_type AS cancer_type, a.hugo_gene_symbol AS hugo_gene_symbol,
               a.altered_samples AS altered_samples, p.profiled_samples AS profiled_samples
        FROM altered a
        JOIN profiled p ON a.cancer_type = p.cancer_type AND a.hugo_gene_symbol = p.hugo_gene_symbol
        WHERE p.profiled_samples >= {MIN_PROFILED_SAMPLES}
        {order_limit}
    """


# Profile types whose samples are gene-based, so 'WES' (no gene panel, every gene
# profiled) means whole-exome / genome-wide coverage. Other types (generic assay,
# expression, ...) have no gene panel at all and would all read as 'WES'.
_GENE_BASED_PROFILE_TYPES = (
    "MUTATION_EXTENDED",
    "COPY_NUMBER_ALTERATION",
    "COPY_NUMBER_ALTERATION_DISCRETE",
    "STRUCTURAL_VARIANT",
    "ANY_MUT_CNA_SV",
)


def build_profiled_counts_live_sql(studies) -> str:
    s = _sql_list(studies)
    return f"""
        WITH
        profiled AS (
            SELECT cancer_study_identifier, alteration_type AS profile_type,
                   sample_unique_id, gene_panel_id
            FROM sample_to_gene_panel_derived
            WHERE cancer_study_identifier IN {s}
            UNION ALL
            SELECT cancer_study_identifier, 'COPY_NUMBER_ALTERATION_DISCRETE' AS profile_type,
                   sample_unique_id, gene_panel_id
            FROM sample_to_gene_panel_derived
            WHERE cancer_study_identifier IN {s}
              AND {_study_profile_filter(("COPY_NUMBER_ALTERATION",))}
            UNION ALL
            SELECT cancer_study_identifier, 'ANY_MUT_CNA_SV' AS profile_type,
                   sample_unique_id, gene_panel_id
            FROM sample_to_gene_panel_derived
            WHERE cancer_study_identifier IN {s}
              AND {_study_profile_filter(_PROFILE_TYPES["any"])}
        ),
        sample_patient AS (
            SELECT sample_unique_id, patient_unique_id
            FROM sample_derived
            WHERE cancer_study_identifier IN {s}
        )
        SELECT * FROM (
            SELECT cancer_study_identifier, 'ALL_SAMPLES' AS profile_type,
                   COUNT(DISTINCT sample_unique_id) AS samples,
                   COUNT(DISTINCT patient_unique_id) AS patients,
                   toUInt64(0) AS wes_samples
            FROM sample_derived
            WHERE cancer_study_identifier IN {s}
            GROUP BY cancer_study_identifier
            UNION ALL
            SELECT p.cancer_study_identifier, p.profile_type,
                   COUNT(DISTINCT p.sample_unique_id),
                   COUNT(DISTINCT nullIf(sp.patient_unique_id, '')),
                   if(p.profile_type IN {_sql_list(_GENE_BASED_PROFILE_TYPES)},
                      COUNT(DISTINCT if(p.gene_panel_id = 'WES', p.sample_unique_id, NULL)),
                      toUInt64(0))
            FROM profiled p
            LEFT JOIN sample_patient sp ON p.sample_unique_id = sp.sample_unique_id
            GROUP BY p.cancer_study_identifier, p.profile_type
        )
        ORDER BY cancer_study_identifier, profile_type = 'ALL_SAMPLES' DESC,
                 profile_type = 'ANY_MUT_CNA_SV' DESC, samples DESC, profile_type
    """


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


def _frequency_row(alteration_type, altered, profiled) -> dict:
    return {
        "alteration_type": alteration_type,
        "altered_samples": int(altered or 0),
        "profiled_samples": int(profiled or 0),
        "frequency_pct": _frequency_pct(altered or 0, profiled or 0),
    }


@server.mcp.tool(
    description="""
    Alteration frequency of ONE gene in ONE study, in one call. Prefer this over
    hand-written SQL for "how often is GENE altered/mutated/amplified in STUDY".

    alteration_type: any (default) | mutation | amplification | deep_deletion |
    structural_variant. 'any' also returns the per-type breakdown.

    Returns rows with columns alteration_type, altered_samples, profiled_samples,
    frequency_pct; profiled_samples is the gene-specific denominator (samples
    whose panel covers the gene, or WES). Report these numbers as-is.
    """
)
@server.run_off_event_loop
def get_alteration_frequency(gene: str, study_id: str, alteration_type: str = "any") -> dict:
    try:
        gene = _validate_gene(gene)
        studies = _study_candidates(study_id)
        alteration_type = _validate_alteration_type(alteration_type)
        genes = _gene_candidates(gene)
        wanted = list(ALTERATION_TYPES) if alteration_type == "any" else [alteration_type]
        label = "domain_tools.alteration_frequency"

        result = {"gene": gene, "study_id": study_id}
        live = server.run_select_query(
            build_alteration_frequency_live_sql(genes, studies), query_label=f"{label}.live"
        )
        row = live[0] if live else {}
        matched_studies = row.get("matched_studies") or []
        matched_genes = row.get("matched_genes") or []
        if not matched_studies:
            return {"error_message": server._study_not_in_deployment_message(study_id)}
        if not matched_genes:
            return {
                "error_message": f"Gene '{gene}' is not in the gene table. Check the symbol "
                "(see cbioportal://gene-resolution-guide for aliases)."
            }
        result["gene"] = matched_genes[0]
        result["study_id"] = matched_studies[0]
        out = []
        for t in wanted:
            altered = row.get(f"altered_{t}", 0)
            if t != alteration_type and not altered:
                continue  # breakdown under 'any' lists only types that occur
            out.append(_frequency_row(t, altered, row.get(_profiled_key(t), 0)))
        result["rows"] = out
        result["provenance"] = _STUDY_PROVENANCE
        return _finish(result, {"source": "live"}, FREQUENCY_COLUMNS)
    except Exception as e:
        logger.error(f"get_alteration_frequency: {e}")
        return {"error_message": str(e)}


@server.mcp.tool(
    description="""
    Top-N most frequently altered genes in ONE study, in one call. Prefer this
    over hand-written SQL for "most mutated / amplified / altered genes in STUDY".

    alteration_type: mutation (default) | amplification | deep_deletion |
    structural_variant | any. top_n: 1-100 (default 10).

    Ranked by altered_samples (like cBioPortal). Each row has hugo_gene_symbol,
    altered_samples, profiled_samples (gene-specific denominator), frequency_pct.
    """
)
@server.run_off_event_loop
def get_top_altered_genes(
    study_id: str, alteration_type: str = "mutation", top_n: int = 10
) -> dict:
    try:
        studies = _study_candidates(study_id)
        alteration_type = _validate_alteration_type(alteration_type)
        top_n = _clamp_top_n(top_n)
        rows, meta = _run_live(
            "domain_tools.top_altered_genes",
            build_top_altered_genes_live_sql(studies, alteration_type, top_n),
        )
        result = {
            "study_id": study_id,
            "alteration_type": alteration_type,
            "rows": [
                {
                    "hugo_gene_symbol": r.get("hugo_gene_symbol"),
                    "altered_samples": int(r.get("altered_samples", 0)),
                    "profiled_samples": int(r.get("profiled_samples", 0)),
                    "frequency_pct": _frequency_pct(
                        r.get("altered_samples", 0), r.get("profiled_samples", 0)
                    ),
                }
                for r in rows
            ],
            "provenance": _STUDY_PROVENANCE,
        }
        if not rows:
            result["note"] = (
                f"No {alteration_type} events found. The study may lack this data type, or "
                "the identifier may be wrong (check list_studies)."
            )
        return _finish(result, meta, TOP_GENES_COLUMNS)
    except Exception as e:
        logger.error(f"get_top_altered_genes: {e}")
        return {"error_message": str(e)}


@server.mcp.tool(
    description="""
    Frequency of ONE gene across cancer types in a cohort, in one call. Prefer
    this over hand-written SQL for "which cancer types have the highest
    GENE mutation/amplification/... frequency".

    alteration_type: mutation (default) | amplification | deep_deletion |
    structural_variant | any. top_n: 1-100 (default 10). preference: a
    cancer_study_query_preferences cohort (default pan_cancer_tcga).

    Cancer types need >= 50 profiled samples (same rule as the recipe views).
    Rows sorted by frequency_pct desc: cancer_type, altered_samples,
    profiled_samples, frequency_pct. CNA denominators here count every
    copy-number profile (incl. log2), as gene_alteration_frequency_by_cancer_type,
    so they can exceed get_alteration_frequency's discrete-only ones.
    """
)
@server.run_off_event_loop
def get_gene_frequency_by_cancer_type(
    gene: str,
    alteration_type: str = "mutation",
    top_n: int = 10,
    preference: str = "pan_cancer_tcga",
) -> dict:
    try:
        gene = _validate_gene(gene)
        alteration_type = _validate_alteration_type(alteration_type)
        preference = _validate_preference(preference)
        top_n = _clamp_top_n(top_n)
        genes = _gene_candidates(gene)
        rows, meta = _run_live(
            "domain_tools.gene_frequency_by_cancer_type",
            build_frequency_by_cancer_type_live_sql(genes, alteration_type, preference, top_n),
        )
        result = {
            "gene": rows[0].get("hugo_gene_symbol", gene) if rows else gene,
            "alteration_type": alteration_type,
            "preference": preference,
            "rows": [
                {
                    "cancer_type": r.get("cancer_type"),
                    "altered_samples": int(r.get("altered_samples", 0)),
                    "profiled_samples": int(r.get("profiled_samples", 0)),
                    "frequency_pct": _frequency_pct(
                        r.get("altered_samples", 0), r.get("profiled_samples", 0)
                    ),
                }
                for r in rows
            ],
            "provenance": _COHORT_PROVENANCE + f"; cancer types with < {MIN_PROFILED_SAMPLES} "
            "profiled samples omitted",
        }
        if not rows:
            result["note"] = (
                "No cancer type qualified. Check the gene symbol, and that the preference "
                "exists: SELECT DISTINCT preference_name FROM cancer_study_query_preferences."
            )
        return _finish(result, meta, CANCER_TYPE_COLUMNS)
    except Exception as e:
        logger.error(f"get_gene_frequency_by_cancer_type: {e}")
        return {"error_message": str(e)}


@server.mcp.tool(
    description="""
    Study-wide sample and patient counts for ONE study: all samples, and samples
    with a profile of each data type. Prefer this over hand-written SQL for "how
    many samples / patients / sequenced samples are in STUDY". These are NOT
    gene-frequency denominators (a panel may not cover a gene): for "% of
    profiled samples with GENE altered" use get_alteration_frequency.

    profile_type: ALL_SAMPLES (every sample; wes_samples is always 0 here);
    ANY_MUT_CNA_SV (mutation, discrete CNA or SV profile);
    COPY_NUMBER_ALTERATION_DISCRETE; and each stored type (MUTATION_EXTENDED,
    COPY_NUMBER_ALTERATION incl. log2, STRUCTURAL_VARIANT, MRNA_EXPRESSION, ...).
    wes_samples = samples whose profile covers all genes (whole exome, or a
    non-panel genome-wide CNA / SV profile); 0 for non-gene types. Counts come from sample profiles
    and can differ from the portal's case-list counts (cancer_study.*_sample_count).
    """
)
@server.run_off_event_loop
def get_profiled_counts(study_id: str) -> dict:
    try:
        studies = _study_candidates(study_id)
        rows, meta = _run_live(
            "domain_tools.profiled_counts", build_profiled_counts_live_sql(studies)
        )
        if not rows:
            return {"error_message": server._study_not_in_deployment_message(study_id)}
        result = {
            "study_id": rows[0].get("cancer_study_identifier", study_id),
            "rows": [
                {
                    "profile_type": r.get("profile_type"),
                    "samples": int(r.get("samples", 0)),
                    "patients": int(r.get("patients", 0)),
                    "wes_samples": int(r.get("wes_samples", 0)),
                }
                for r in rows
            ],
        }
        return _finish(result, meta, PROFILED_COUNTS_COLUMNS)
    except Exception as e:
        logger.error(f"get_profiled_counts: {e}")
        return {"error_message": str(e)}


ARM_COLUMNS = ("samples", "measured", "gain", "loss", "unchanged", "missing")


def _arm_filters(primary_site, oncotree_codes):
    filters = {}
    if primary_site is not None:
        site = primary_site.strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9 ._/-]{0,63}", site):
            raise ValueError("Invalid primary_site")
        # Keep spaces and punctuation out of SQL literals.
        filters["PRIMARY_SITE"] = (
            f"lower(trimBoth(attribute_value)) = unhex({_sql_str(site.encode().hex())})"
        )
    if oncotree_codes is not None:
        if not 1 <= len(oncotree_codes) <= 100:
            raise ValueError("Provide 1 to 100 explicit OncoTree codes")
        codes = sorted({code.strip().upper() for code in oncotree_codes})
        if any(not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,63}", code) for code in codes):
            raise ValueError("Invalid OncoTree code")
        filters["ONCOTREE_CODE"] = f"upper(trimBoth(attribute_value)) IN {_sql_list(codes)}"
    return filters


def _arm_metadata_sql(studies, feature):
    # Check feature availability independently of whether the selected samples have calls.
    ids = _sql_list(studies)
    return f"""
        SELECT s.cancer_study_identifier AS study_id,
               groupUniqArrayIf(p.profile, p.profile != '') AS profiles
        FROM cancer_study AS s
        LEFT JOIN (
            SELECT gp.cancer_study_identifier AS study, gp.stable_id AS profile
            FROM genetic_profile AS gp
            JOIN generic_assay_profile_entity_derived AS e
              ON gp.cancer_study_identifier = e.cancer_study_identifier
             AND gp.stable_id = e.profile_stable_id
            WHERE gp.cancer_study_identifier IN {ids}
              AND gp.generic_assay_type = 'ARMLEVEL_CNA' AND gp.datatype = 'CATEGORICAL'
              AND gp.patient_level = 0 AND e.entity_stable_id = {_sql_str(feature)}
        ) AS p ON s.cancer_study_identifier = p.study
        WHERE s.cancer_study_identifier IN {ids}
        GROUP BY s.cancer_study_identifier
    """


def _arm_counts_sql(study_id, profile, feature, filters, include_qc=False):
    study = _sql_str(study_id)
    conditions = ""
    for name, predicate in filters.items():
        conditions += f"""
            AND sample_unique_id IN (
                SELECT sample_unique_id FROM clinical_data_derived
                WHERE cancer_study_identifier = {study} AND type = 'sample'
                  AND attribute_name = {_sql_str(name)} AND {predicate}
            )"""
    qc_select = qc_join = qc_group = ""
    if include_qc:
        # Collapse duplicate sample flags before joining, including equivalent encodings.
        qc_select = "coalesce(nullIf(qc_status, ''), 'missing') AS qc_flag,"
        qc_join = f"""
            LEFT JOIN (
                SELECT sample_unique_id,
                       if(uniqExact(flag) = 1, any(flag), 'conflict') AS qc_status
                FROM (
                    SELECT sample_unique_id,
                           multiIf(lower(trimBoth(attribute_value)) IN ('true', 'pass'), 'pass',
                                   lower(trimBoth(attribute_value)) IN ('false', 'fail'), 'fail',
                                   'unknown') AS flag
                    FROM clinical_data_derived
                    WHERE cancer_study_identifier = {study} AND type = 'sample'
                      AND attribute_name = 'FACETS_QC'
                      AND lower(trimBoth(attribute_value)) NOT IN ('', 'na', 'n/a')
                )
                GROUP BY sample_unique_id
            ) AS qc ON qc.sample_unique_id = cohort.sample_unique_id
        """
        qc_group = "GROUP BY qc_flag ORDER BY qc_flag"
    # profile_type and entity_stable_id lead the large assay table sort key.
    # One row per sample on both sides. A missing right row is '' or NULL
    # depending on join_use_nulls. Never let it count as Unchanged.
    return f"""
        SELECT {qc_select} count() AS samples,
               countIf(status = 'Gain') AS gain, countIf(status = 'Loss') AS loss,
               countIf(status = 'Unchanged') AS unchanged,
               countIf(ifNull(status, '') = '') AS missing
        FROM (
            SELECT DISTINCT sample_unique_id FROM sample_derived
            WHERE cancer_study_identifier = {study} {conditions}
        ) AS cohort
        LEFT JOIN (
            SELECT sample_unique_id,
                   if(uniqExact(value) = 1, any(value), 'conflict') AS status
            FROM generic_assay_data_derived
            WHERE cancer_study_identifier = {study}
              AND profile_type = {_sql_str(profile.removeprefix(study_id + '_'))}
              AND profile_stable_id = {_sql_str(profile)}
              AND entity_stable_id = {_sql_str(feature)}
              AND generic_assay_type = 'ARMLEVEL_CNA' AND datatype = 'CATEGORICAL'
              AND patient_level = 0 AND value NOT IN ('', 'NA', 'N/A')
            GROUP BY sample_unique_id
        ) AS calls USING (sample_unique_id)
        {qc_join} {qc_group}
    """


@server.mcp.tool(
    description="""
    Count sample-level chromosome arm copy-number calls in one study.
    Prefer this over hand-written SQL for arm status (e.g. arm="12p").
    Optionally filter by exact sample PRIMARY_SITE and/or an explicit list of
    ONCOTREE_CODE values (case insensitive, no automatic descendant expansion).
    Returns distinct samples, measured, Gain, Loss, Unchanged and missing.
    Set include_facets_qc to also split these counts by sample FACETS_QC.
    This quality flag describes the analysis. It does not invalidate a call.
    Requires a categorical ARMLEVEL_CNA profile with an <arm>_status feature.
    Specimen codes cannot establish patient histology. Arm gain alone cannot
    establish an isochromosome.
    """
)
@server.run_off_event_loop
def get_chromosome_arm_counts(
    study_id: str,
    arm: str,
    primary_site: str | None = None,
    oncotree_codes: list[str] | None = None,
    include_facets_qc: bool = False,
) -> dict:
    try:
        studies = _study_candidates(study_id)
        arm = arm.strip()
        if not re.fullmatch(r"(?:[1-9]|1[0-9]|2[0-2]|X|Y)[pq]", arm):
            raise ValueError("Invalid chromosome arm. Use an arm such as 12p.")
        filters = _arm_filters(primary_site, oncotree_codes)
        feature = arm + "_status"
        rows, meta = _run_live("domain_tools.arm_profiles", _arm_metadata_sql(studies, feature))
        if not rows:
            return {"error_message": server._study_not_in_deployment_message(study_id)}
        match = next((r for r in rows if r["study_id"] == studies[0]), rows[0])
        study = match["study_id"]
        profiles = match["profiles"]
        if not profiles:
            return _finish(
                {
                    "study_id": study,
                    "feature": feature,
                    "available": False,
                    "note": f"No sample-level categorical ARMLEVEL_CNA profile for {arm}.",
                    "rows": [],
                },
                meta,
                ARM_COLUMNS,
            )
        if len(profiles) != 1:
            return {"error_message": f"Multiple profiles for {arm}. Cannot combine arm calls."}
        requested = set(filters)
        if include_facets_qc:
            requested.add("FACETS_QC")
        with_qc = False
        if requested:
            fields, _ = _run_live(
                "domain_tools.arm_fields",
                f"""
                SELECT DISTINCT attribute_name FROM clinical_data_derived
                WHERE cancer_study_identifier = {_sql_str(study)} AND type = 'sample'
                  AND attribute_name IN {_sql_list(sorted(requested))}
                  AND trimBoth(attribute_value) != ''
                  AND (attribute_name != 'FACETS_QC'
                       OR lower(trimBoth(attribute_value)) NOT IN ('na', 'n/a'))
            """,
            )
            available = {r["attribute_name"] for r in fields}
            with_qc = include_facets_qc and "FACETS_QC" in available
            missing = filters.keys() - available
            if missing:
                return {"error_message": "Unavailable sample fields: " + ", ".join(sorted(missing))}
        rows, meta = _run_live(
            "domain_tools.arm_counts",
            _arm_counts_sql(study, profiles[0], feature, filters, with_qc),
        )
        total = dict.fromkeys(ARM_COLUMNS, 0)
        breakdown = []
        for group in rows:
            row = {k: int(group[k]) for k in ARM_COLUMNS if k != "measured"}
            row["measured"] = row["gain"] + row["loss"] + row["unchanged"]
            if row["measured"] + row["missing"] != row["samples"]:
                return {
                    "error_message": "Conflicting or unrecognized chromosome arm calls."
                }
            for key in ARM_COLUMNS:
                total[key] += row[key]
            if with_qc:
                breakdown.append({"status": group["qc_flag"], **row})
        result = {
            "study_id": study,
            "available": True,
            "profile": profiles[0],
            "feature": feature,
            "primary_site": primary_site,
            "oncotree_codes": oncotree_codes,
            "rows": [total],
        }
        if include_facets_qc:
            result["facets_qc"] = {"available": with_qc, "rows": breakdown}
        if arm == "12p":
            result["note"] = "12p gain alone cannot establish isochromosome 12p."
        return _finish(result, meta, ARM_COLUMNS)
    except Exception as e:
        logger.error(f"get_chromosome_arm_counts: {e}")
        return {"error_message": str(e)}
