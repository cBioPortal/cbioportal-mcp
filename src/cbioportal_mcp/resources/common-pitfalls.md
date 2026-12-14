# Common Query Pitfalls Guide

## Overview
This guide highlights frequent mistakes when analyzing cBioPortal data and provides solutions to avoid them.

## Critical Pitfalls

### 1. MUTATION FREQUENCY ERRORS

#### ❌ WRONG: Using study-wide totals for gene frequencies
```sql
-- INCORRECT - This gives wrong frequencies!
SELECT
    hugo_gene_symbol,
    COUNT(DISTINCT sample_unique_id) as altered_samples,
    (SELECT COUNT(DISTINCT sample_unique_id)
     FROM genomic_event_derived
     WHERE cancer_study_identifier = 'your_study_id') as total_samples
FROM genomic_event_derived
WHERE variant_type = 'mutation' AND cancer_study_identifier = 'your_study_id'
GROUP BY hugo_gene_symbol;
```
**Problem**: Different genes have different profiling coverage - you can't use study-wide totals!

#### ❌ WRONG: Not using gene-specific profiling denominators
```sql
-- INCORRECT - Missing gene-specific denominators
SELECT
    hugo_gene_symbol,
    COUNT(DISTINCT sample_unique_id) as altered_samples
FROM genomic_event_derived
WHERE variant_type = 'mutation'
GROUP BY hugo_gene_symbol;
-- Missing: WHERE ARE THE DENOMINATORS FOR EACH GENE?
```

#### ❌ WRONG: Skipping individual gene profiling queries
**Problem**: Failing to run separate profiling queries for EACH gene in results.
**Each gene has different coverage**: TP53 might be profiled in 25,040 samples, MUC16 in 23,000, etc.

#### ✅ CORRECT: Complete gene-specific workflow
```sql
-- STEP 1: Get altered counts per gene
SELECT
    hugo_gene_symbol,
    entrez_gene_id,
    COUNT(DISTINCT CASE WHEN off_panel = 0 THEN sample_unique_id END) AS numberOfAlteredSamplesOnPanel,
    COUNT(*) AS totalMutationEvents
FROM genomic_event_derived
WHERE variant_type = 'mutation' AND mutation_status != 'UNCALLED'
GROUP BY entrez_gene_id, hugo_gene_symbol
ORDER BY numberOfAlteredSamplesOnPanel DESC;

-- STEP 2: FOR EACH GENE, run this profiling query:
SELECT COUNT(DISTINCT stgp.sample_unique_id) AS numberOfProfiledSamples
FROM sample_to_gene_panel_derived stgp
JOIN gene_panel_to_gene_derived gpg ON stgp.gene_panel_id = gpg.gene_panel_id
WHERE stgp.alteration_type = 'MUTATION_EXTENDED'
  AND gpg.gene = 'TP53'  -- Replace with each gene from Step 1
  AND stgp.cancer_study_identifier = 'your_study_id';
-- WES samples (gene_panel_id = 'WES') are listed under every gene here, so this
-- one query already counts them; prefer the mutation_panel_gene_coverage /
-- mutation_wes_coverage views, which separate the two cases.

-- STEP 3: Calculate frequency = numberOfAlteredSamplesOnPanel / numberOfProfiledSamples * 100
```

#### WORKFLOW REQUIREMENTS VIOLATIONS:
- **Missing denominator columns**: Must show gene-specific profiled samples per row
- **Wrong table format**: Should be | Gene | # Mutations | # Samples | Profiled Samples | Sample % |
- **Not replacing gene symbols**: Must replace 'TP53' with actual gene for each query
- **Using study totals**: Never use genomic_event_derived for total sample counts

### 2. OFF-PANEL MUTATION INCLUSION

#### ❌ Wrong: Including off-panel mutations
```sql
-- INCORRECT - Includes mutations outside gene panels
SELECT COUNT(*) FROM genomic_event_derived WHERE variant_type = 'mutation';
```

#### ✅ Correct: Filter out off-panel mutations
```sql
-- CORRECT - Only on-panel mutations
SELECT COUNT(*)
FROM genomic_event_derived
WHERE variant_type = 'mutation' AND off_panel = 0;
```

### 3. MUTATION STATUS FILTERING ERRORS

#### ❌ WRONG: Filtering mutation_status = 'SOMATIC'
```sql
-- INCORRECT - Too restrictive filtering
SELECT COUNT(*)
FROM genomic_event_derived
WHERE variant_type = 'mutation' AND mutation_status = 'SOMATIC';
```
**Problem**: This excludes valid mutations with status 'UNKNOWN' and other non-SOMATIC statuses!

#### ❌ WRONG: Including uncalled mutations
```sql
-- INCORRECT - Includes uncalled/uncertain mutations
SELECT COUNT(*) FROM genomic_event_derived WHERE variant_type = 'mutation';
```

#### ✅ CORRECT: Exclude UNCALLED only, include ALL other statuses
```sql
-- CORRECT - Include SOMATIC, UNKNOWN, etc. but exclude UNCALLED
SELECT COUNT(*)
FROM genomic_event_derived
WHERE variant_type = 'mutation' AND mutation_status != 'UNCALLED';
```
**Key**: Include ALL statuses ('SOMATIC', 'UNKNOWN', etc.) except 'UNCALLED'

**Germline-only**: filter with `upper(mutation_status) = 'GERMLINE'`. Spellings vary by study ('Germline', 'GERMLINE'); `= 'Germline'` drops whole studies (e.g. pog570_bcgsc_2020).

### 4. MISSING STUDY FILTERS

#### ❌ Wrong: Querying across all studies
```sql
-- INCORRECT - Results mix different studies/platforms
SELECT hugo_gene_symbol, COUNT(*) as mutations
FROM genomic_event_derived
WHERE variant_type = 'mutation'
GROUP BY hugo_gene_symbol;
```

#### ✅ Correct: Always filter by study
```sql
-- CORRECT - Study-specific analysis
SELECT hugo_gene_symbol, COUNT(*) as mutations
FROM genomic_event_derived
WHERE variant_type = 'mutation' AND cancer_study_identifier = 'your_study_id'
GROUP BY hugo_gene_symbol;
```

### 5. PATIENT VS SAMPLE CONFUSION

#### ❌ Wrong: Mixing patient and sample counts
```sql
-- INCORRECT - Mixing levels of aggregation
SELECT
    COUNT(DISTINCT patient_unique_id) as patients,
    COUNT(DISTINCT sample_unique_id) as samples,
    -- This calculation is meaningless!
    (COUNT(DISTINCT patient_unique_id) / COUNT(DISTINCT sample_unique_id)) as ratio
FROM clinical_data_derived;
```

#### ✅ Correct: Keep aggregation levels separate
```sql
-- CORRECT - Separate patient and sample analysis
SELECT
    'Patient Level' as analysis_level,
    COUNT(DISTINCT patient_unique_id) as count
FROM clinical_data_derived
WHERE cancer_study_identifier = 'your_study_id'
UNION ALL
SELECT
    'Sample Level' as analysis_level,
    COUNT(DISTINCT sample_unique_id) as count
FROM clinical_data_derived
WHERE cancer_study_identifier = 'your_study_id';
```

### 5b. SAMPLE TYPE FILTERING ERRORS

#### ❌ WRONG: Using `sample_type` column instead of clinical attribute
```sql
-- INCORRECT - sample_derived.sample_type is NOT the primary/metastatic distinction!
SELECT COUNT(*) as primary_samples
FROM sample_derived
WHERE cancer_study_identifier = 'your_study_id'
  AND sample_type = 'Primary';  -- WRONG COLUMN!
-- Returns 0 because sample_type contains "Primary Solid Tumor" for ALL samples
```
**Problem**: The `sample_derived.sample_type` column contains general classifications like "Primary Solid Tumor" (for all tumor samples). It does NOT distinguish between primary vs metastatic samples!

#### ❌ WRONG: Assuming all samples are "Primary"
```sql
-- INCORRECT - This counts ALL samples, not just primary samples!
SELECT COUNT(DISTINCT sample_unique_id) as primary_samples
FROM clinical_data_derived
WHERE cancer_study_identifier = 'msk_chord_2024';
-- Returns 25,040 (total samples), not 15,928 (primary samples)
```
**Problem**: Studies often have multiple sample types (Primary, Metastasis, Recurrence, etc.). Never assume all samples are primary!

#### ✅ CORRECT: Use clinical_data_derived with SAMPLE_TYPE attribute
```sql
-- CORRECT - Filter using SAMPLE_TYPE attribute in clinical_data_derived
SELECT COUNT(DISTINCT sample_unique_id) as primary_samples
FROM clinical_data_derived
WHERE cancer_study_identifier = 'msk_chord_2024'
  AND attribute_name = 'SAMPLE_TYPE'
  AND attribute_value = 'Primary';
-- Returns 15,928 (actual primary samples)
```

#### ✅ CORRECT: First check sample type distribution
```sql
-- ALWAYS check what sample types exist in a study first
SELECT
    attribute_value as sample_type,
    COUNT(DISTINCT sample_unique_id) as sample_count
FROM clinical_data_derived
WHERE cancer_study_identifier = 'your_study_id'
  AND attribute_name = 'SAMPLE_TYPE'
GROUP BY attribute_value
ORDER BY sample_count DESC;
```

**Critical Distinction:**
| Column/Attribute | Location | Contains | Use For |
|------------------|----------|----------|---------|
| `sample_derived.sample_type` | sample_derived | General class (e.g., "Primary Solid Tumor") | NOT for primary/metastatic queries |
| `SAMPLE_TYPE` attribute | clinical_data_derived | Specific type (Primary, Metastasis, etc.) | Primary vs metastatic filtering |

**Common SAMPLE_TYPE Values (clinical_data_derived):**
| Sample Type | Description |
|-------------|-------------|
| `Primary` | Primary tumor samples |
| `Metastasis` | Metastatic tumor samples |
| `Local Recurrence` | Locally recurrent tumors |
| `Unknown` | Sample type not specified |

**Key Rule**: When asked about "primary samples", "metastatic samples", etc., ALWAYS use `clinical_data_derived` with `attribute_name = 'SAMPLE_TYPE'`. NEVER use the `sample.sample_type` column!

### 5c. FABRICATING OncoKB / DRIVER MUTATION ANNOTATIONS

#### ❌ Wrong: Claiming mutations are OncoKB-annotated drivers without querying driver data
```sql
-- INCORRECT - assuming all truncating mutations are "OncoKB drivers"
SELECT hugo_gene_symbol, mutation_variant, mutation_type
FROM genomic_event_derived
WHERE cancer_study_identifier = 'coadread_mskcc_2017'
    AND hugo_gene_symbol = 'BRAF'
    AND variant_type = 'mutation'
-- Then claiming: "These are all OncoKB-annotated driver mutations"
```
**Problem**: Not all mutations in a gene are drivers. OncoKB driver annotations are separate from mutation occurrence data. Truncating mutations, missense mutations, etc. are NOT automatically "drivers" — they must be specifically annotated by OncoKB.

#### ✅ Correct: Check for driver annotation columns first
```sql
-- Step 1: Check if driver annotation columns exist
-- Use clickhouse_list_table_columns('genomic_event_derived')
-- and look for columns with "driver" in the name

-- Step 2: If driver columns exist, use them to filter
-- driver_filter holds '' when unannotated, so IS NOT NULL matches every row
SELECT hugo_gene_symbol, mutation_variant, driver_filter
FROM genomic_event_derived
WHERE cancer_study_identifier = 'msk_impact_2017'
    AND hugo_gene_symbol = 'BRAF'
    AND variant_type = 'mutation'
    AND driver_filter != '';

-- Step 3: If driver columns do NOT exist or are empty for the study, inform the user:
-- "Driver mutation annotations are not available in the current database.
--  Use the cBioPortal web interface with OQL DRIVER syntax (e.g., BRAF: MUT_DRIVER)"
```

`driver_filter` values and the full oncogenic-only workflow: mutation-frequency-guide, "Driver / Oncogenic Mutations Only".

The `oncoprint`, `alteration_cooccurrence`, `survival_curve` and `alteration_enrichment` tools accept these modifiers in OQL, but return an error (not an empty track) for studies whose events carry no `driver_filter` annotation — almost all of them. Say so rather than presenting all mutations as drivers.

If the driver query returns no rows (e.g. `driver_filter` is '' in all 78,142 msk_impact_2017 mutation rows), still return the full per-variant table, labelled "not filtered for OncoKB status", together with the OQL `MUT_DRIVER` link suggestion.

**OQL DRIVER syntax (for reference — used in cBioPortal web UI, not SQL):**
- `TP53: DRIVER` — all OncoKB-annotated driver alterations (mutations, fusions, CNAs)
- `BRAF: MUT_DRIVER` — OncoKB-annotated driver mutations in BRAF
- `BRAF: AMP_DRIVER` — OncoKB-annotated driver amplifications
- `BRAF: HOMDEL_DRIVER` — OncoKB-annotated driver deletions

Both `DRIVER` and `MUT_DRIVER` are correct; pick by the question. Use `MUT_DRIVER` when the user asks about mutations, `DRIVER` when they ask about any driver alteration (mutation, CNA or structural variant).

**Key rules:**
1. NEVER claim a mutation is an "OncoKB driver" without confirming from driver annotation data
2. Always check for driver columns before answering driver mutation questions
3. If driver data is unavailable, say so and suggest the web UI with OQL DRIVER syntax
4. "Frequently mutated" does NOT mean "oncogenic" or "driver"

## Data Type Pitfalls

### 6. STRING VS NUMERIC COMPARISONS

#### ❌ Wrong: Treating numbers as strings
```sql
-- INCORRECT - String comparison gives wrong results
SELECT * FROM clinical_data_derived
WHERE attribute_name = 'AGE' AND attribute_value > '50';  -- String comparison!
```

#### ✅ Correct: Convert with toFloat64OrNull
`attribute_value` is a String for every attribute. `CAST(attribute_value AS Float64)` and `toFloat64(attribute_value)` fail the whole query on a value such as `'NA'` or `''`; `toFloat64OrNull` returns NULL for them instead, so those rows silently drop out of comparisons and averages. Count them with `countIf(toFloat64OrNull(attribute_value) IS NULL)` and report how many were excluded.
```sql
-- CORRECT - Numeric comparison
SELECT * FROM clinical_data_derived
WHERE attribute_name = 'AGE' AND toFloat64OrNull(attribute_value) > 50;
```

### 7. NULL VALUE HANDLING

#### ❌ Wrong: Ignoring NULL values
```sql
-- INCORRECT - NULLs are ignored in calculations
SELECT AVG(toFloat64OrNull(attribute_value)) as avg_age
FROM clinical_data_derived
WHERE attribute_name = 'AGE';
```

#### ✅ Correct: Explicit NULL handling
```sql
-- CORRECT - Handle NULLs explicitly
SELECT
    AVG(toFloat64OrNull(attribute_value)) as avg_age,
    COUNT(*) as total_records,
    countIf(toFloat64OrNull(attribute_value) IS NOT NULL) as numeric_records
FROM clinical_data_derived
WHERE attribute_name = 'AGE';
```

## Join Pitfalls

### 8. INCORRECT JOINS

#### ❌ Wrong: Joining on wrong keys
```sql
-- INCORRECT - sample ids repeat across studies, so joining on the stable id alone mixes studies
SELECT *
FROM sample_derived s
JOIN clinical_data_derived cd ON cd.sample_unique_id = s.sample_stable_id;  -- Wrong keys!
```

#### ✅ Correct: Use proper join keys
```sql
-- CORRECT - join on the globally unique id
SELECT *
FROM sample_derived s
JOIN clinical_data_derived cd ON cd.sample_unique_id = s.sample_unique_id;
```

### 9. CARTESIAN PRODUCTS

#### ❌ Wrong: Missing join conditions
```sql
-- INCORRECT - Creates cartesian product
SELECT *
FROM genomic_event_derived g, clinical_data_derived c
WHERE g.cancer_study_identifier = 'your_study_id'
  AND c.cancer_study_identifier = 'your_study_id';
```

#### ✅ Correct: Proper join condition
```sql
-- CORRECT - Join on sample ID
SELECT *
FROM genomic_event_derived g
JOIN clinical_data_derived c ON g.sample_unique_id = c.sample_unique_id
WHERE g.cancer_study_identifier = 'your_study_id';
```

### 22. LEFT JOIN DOES NOT PRODUCE NULLs IN CLICKHOUSE

Unmatched right-side columns get their type's default value (`''` for String, `0` for numbers), not NULL. `WHERE r.col IS NULL` matches nothing and `CASE WHEN r.col IS NOT NULL` is always true, so every row silently lands in one group. `SETTINGS join_use_nulls=1` is rejected (queries run read-only).

#### ❌ Wrong: anti-join / group label via IS NULL
```sql
-- KRAS-mutant patients with vs without TP53 (pancan_pcawg_2020)
SELECT CASE WHEN t.patient_unique_id IS NOT NULL THEN 'TP53 + KRAS' ELSE 'KRAS only' END AS grp, count()
FROM (SELECT DISTINCT patient_unique_id FROM genomic_event_derived
      WHERE cancer_study_identifier = 'pancan_pcawg_2020' AND hugo_gene_symbol = 'KRAS'
        AND variant_type = 'mutation' AND mutation_status != 'UNCALLED') k
LEFT JOIN (SELECT DISTINCT patient_unique_id FROM genomic_event_derived
      WHERE cancer_study_identifier = 'pancan_pcawg_2020' AND hugo_gene_symbol = 'TP53'
        AND variant_type = 'mutation' AND mutation_status != 'UNCALLED') t
  ON k.patient_unique_id = t.patient_unique_id
GROUP BY grp;
-- Returns 'TP53 + KRAS' = 272, no 'KRAS only' row. Wrong.
```

#### ✅ Correct: test membership with IN / NOT IN (or countIf)
```sql
SELECT
    multiIf(patient_unique_id IN (
        SELECT patient_unique_id FROM genomic_event_derived
        WHERE cancer_study_identifier = 'pancan_pcawg_2020' AND hugo_gene_symbol = 'TP53'
          AND variant_type = 'mutation' AND mutation_status != 'UNCALLED'),
      'TP53 + KRAS', 'KRAS only') AS grp,
    count() AS patients,
    countIf(patient_unique_id IN (
        SELECT patient_unique_id FROM clinical_data_derived
        WHERE cancer_study_identifier = 'pancan_pcawg_2020' AND attribute_name = 'OS_MONTHS'
          AND toFloat64OrNull(attribute_value) IS NOT NULL)) AS with_os
FROM (SELECT DISTINCT patient_unique_id FROM genomic_event_derived
      WHERE cancer_study_identifier = 'pancan_pcawg_2020' AND hugo_gene_symbol = 'KRAS'
        AND variant_type = 'mutation' AND mutation_status != 'UNCALLED')
GROUP BY grp;
-- KRAS only = 85 (3 with OS), TP53 + KRAS = 187 (1 with OS)
```

If you must LEFT JOIN, test the default value instead: `WHERE t.patient_unique_id = ''` (String) or `= 0` (numeric).

## Performance Pitfalls

### 10. INEFFICIENT QUERIES

#### ❌ Wrong: Multiple subqueries
```sql
-- INCORRECT - Inefficient repeated subqueries
SELECT
    hugo_gene_symbol,
    (SELECT COUNT(*) FROM genomic_event_derived WHERE hugo_gene_symbol = g.hugo_gene_symbol) as total
FROM genomic_event_derived g;
```

#### ✅ Correct: Use aggregation
```sql
-- CORRECT - Single aggregation query
SELECT
    hugo_gene_symbol,
    COUNT(*) as total
FROM genomic_event_derived
GROUP BY hugo_gene_symbol;
```

### 10b. RESOLVING STUDY IDENTIFIERS VIA A SUBQUERY ON A FACT TABLE

`cancer_study` is a 539-row dimension table with every `cancer_study_identifier`
in the deployment. `genetic_alteration_derived`, `genomic_event_derived`, and
`clinical_data_derived` are multi-billion-row fact tables. Never use a fact
table to look up which study identifiers match a pattern — resolve against
`cancer_study` (or `list_studies()` / `search_oncotree()`) first.

#### ❌ Wrong: subquery on a fact table just to find study identifiers
```sql
-- INCORRECT - scans the whole 10.29B-row fact table to resolve study IDs
SELECT hugo_gene_symbol, alteration_value
FROM genetic_alteration_derived
WHERE cancer_study_identifier IN (
    SELECT DISTINCT cancer_study_identifier
    FROM genetic_alteration_derived
    WHERE cancer_study_identifier LIKE '%brca%'
)
AND profile_type = 'mrna';
```

#### ✅ Correct: resolve against the small dimension table, then pass a literal list
```sql
-- Step 1: resolve against cancer_study (539 rows)
SELECT cancer_study_identifier FROM cancer_study
WHERE cancer_study_identifier LIKE '%brca%';

-- Step 2: use the resolved identifiers as a literal IN (...) list
SELECT hugo_gene_symbol, alteration_value
FROM genetic_alteration_derived
WHERE cancer_study_identifier IN ('brca_metabric', 'brca_tcga_pan_can_atlas_2018')
AND profile_type = 'mrna';
```

**Key rule:** If you need to know *which* studies match something, ask
`cancer_study` (or `list_studies`/`search_oncotree`), never a fact table —
even a `DISTINCT` subquery still has to scan every row of the fact table to
find the distinct values.

## CNA and Column Name Pitfalls

### 11. CNA VALUES ARE NUMERIC, NOT STRINGS

#### ❌ Wrong: Using string values for CNA
```sql
-- INCORRECT - cna_alteration is numeric!
SELECT * FROM genomic_event_derived
WHERE cna_alteration = 'AMP';
```

#### ✅ Correct: Use numeric values
```sql
-- CORRECT - Use numeric codes
SELECT * FROM genomic_event_derived
WHERE cna_alteration = 2;   -- 2 = Amplification
-- OR
WHERE cna_alteration = -2;  -- -2 = Homozygous Deletion
```

`genomic_event_derived` stores only 2 and -2. For shallow deletion (-1), gain (1) or diploid (0), query `genetic_alteration_derived WHERE profile_type = 'gistic'` — see the CNA section of `cbioportal://mutation-frequency-guide`. Zero rows for `cna_alteration = -1` does not mean no shallow deletions.

### 12. WRONG COLUMN NAMES

#### ❌ Wrong: Using non-existent column names
```sql
-- INCORRECT - 'protein_change' doesn't exist
SELECT protein_change FROM genomic_event_derived;
```

#### ✅ Correct: Use actual column names
```sql
-- CORRECT - Use 'mutation_variant' for protein changes
SELECT mutation_variant FROM genomic_event_derived;
```

**Key column reference:**
| Wrong | Correct |
|-------|---------|
| `protein_change` | `mutation_variant` |
| `amino_acid_change` | `mutation_variant` |

## ClickHouse-Specific Pitfalls

### 13. CTE COLUMN REFERENCE ISSUES

ClickHouse has limitations with CTEs - you can't always reference CTE column aliases in outer expressions.

#### ❌ Wrong: Referencing CTE aliases in calculations
```sql
-- MAY FAIL - CTE alias reference issues
WITH stats AS (
    SELECT patient_id, MAX(CASE WHEN gene='TP53' THEN 1 ELSE 0 END) as tp53
    FROM genomic_event_derived WHERE variant_type = 'mutation' GROUP BY patient_unique_id
)
SELECT SUM(tp53) FROM stats;  -- 'tp53' may not be recognized
```

#### ✅ Correct: Use subquery instead
```sql
-- CORRECT - Use subquery for complex aggregations
SELECT SUM(tp53) FROM (
    SELECT patient_id, MAX(CASE WHEN gene='TP53' THEN 1 ELSE 0 END) as tp53
    FROM genomic_event_derived WHERE variant_type = 'mutation' GROUP BY patient_unique_id
);
```

### 14. PREMATURELY DECLARING SOMETHING OUT OF SCOPE

#### ❌ Wrong: Immediately saying something is out of scope without checking
```
User: "Can you show me the Minerva viewer for the OHSU HTAN sample?"
Bot: "This is outside the scope of cBioPortal data. Please visit the HTAN Data Portal."
```

#### ✅ Correct: Search for relevant data before declaring out of scope
```sql
-- Step 1: Search for relevant studies
SELECT cancer_study_identifier, name FROM cancer_study
WHERE name ILIKE '%HTAN%' OR cancer_study_identifier ILIKE '%htan%';

-- Step 2: Check resource definitions for relevant resources
SELECT resource_id, display_name, description, resource_type
FROM resource_definition
WHERE display_name ILIKE '%Minerva%' OR description ILIKE '%Minerva%';

-- Step 3: Check sample-level resource links for matching studies
SELECT r.url, rd.display_name as resource_name, r.sample_id
FROM resource r
JOIN resource_definition rd ON r.resource_id = rd.resource_id AND r.cancer_study_identifier = rd.cancer_study_identifier
WHERE r.resource_scope = 'SAMPLE' AND r.cancer_study_identifier ILIKE '%htan%';
```

**Key rule:** cBioPortal stores external resource links in `resource` (with `resource_scope` values `SAMPLE`, `PATIENT`, or `STUDY`) and `resource_definition` tables. Always check these before saying something is out of scope.

### 15. HALLUCINATED TABLES OR COLUMNS

#### ❌ Wrong: Querying tables or columns that don't exist
```sql
-- INCORRECT - assumes an 'oncokb_annotations' table exists
SELECT * FROM oncokb_annotations WHERE gene = 'BRAF';

-- INCORRECT - assumes a 'tumor_grade' column exists
SELECT tumor_grade FROM clinical_data_derived WHERE cancer_study_identifier = 'brca_tcga';
```

#### ✅ Correct: Always verify schema before querying
```sql
-- Step 1: Verify the table exists
-- Use clickhouse_list_tables tool first

-- Step 2: Verify columns exist
-- Use clickhouse_list_table_columns(table) tool first

-- Step 3: Only then build your query using confirmed tables and columns
SELECT attribute_value FROM clinical_data_derived
WHERE attribute_name = 'TUMOR_GRADE' AND cancer_study_identifier = 'brca_tcga';
```

**Key rule:** Never assume a table or column exists. Always check with `clickhouse_list_tables` and `clickhouse_list_table_columns` first.

#### ❌ Wrong: counting a study's samples through patient/sample joins
```sql
-- INCORRECT - can differ from the portal's study list by a few samples
SELECT cancer_study_identifier, COUNT(DISTINCT sample_unique_id) as sample_count
FROM sample_derived
WHERE cancer_study_identifier = 'brca_metabric'
GROUP BY cancer_study_identifier;
```

#### ✅ Correct: read the precomputed columns on cancer_study
```sql
-- CORRECT - the same numbers the portal shows; see sample-filtering-guide §4 for the other data-type columns
SELECT cancer_study_identifier, sample_count, mutation_sample_count, cna_sample_count
FROM cancer_study
WHERE cancer_study_identifier = 'brca_metabric';
```

#### ❌ Wrong: `corrSpearman(...)` — not a real ClickHouse function
```sql
-- INCORRECT - ClickHouse has no corrSpearman function; this errors
SELECT corrSpearman(a.v, b.v) AS spearman_correlation
FROM a JOIN b USING (sample_unique_id);
```

#### ✅ Correct: `rankCorr(...)` is ClickHouse's Spearman-correlation function
```sql
-- CORRECT - rankCorr computes Spearman's rank correlation
SELECT rankCorr(a.v, b.v) AS spearman_correlation
FROM a JOIN b USING (sample_unique_id);
-- See gene_pair_coexpression in sql/5-gene-expression-views.sql for the
-- full working pattern, or cbioportal://gene-expression-guide.
```

### 16. SILENT QUERY SUBSTITUTION ("did you mean...")

When the user's wording differs from canonical terminology (e.g. "V600V" looks like "V600E" with a typo, or "point mutation" sounds like "missense"), it is forbidden to silently rewrite the question and answer the rewritten version. Doing so produces an answer that looks confident but is for a different question — the user cannot tell what was changed.

#### ❌ Wrong: silently substitute

> User: *"Find patients in colorectal cancer with the V600V alteration in BRAF"*
> Agent: *(internally treats this as V600E)* "I found 412 samples with BRAF V600E in colorectal studies..."

> User: *"What is the most prevalent TP53 mutation in uterine cancer that is not a point mutation?"*
> Agent: *(internally treats "point mutation" = "missense", silently excludes only missense)* "The most prevalent non-missense TP53 mutation is..."

#### ✅ Correct: answer the literal question, flag any normalization

For an unusual-looking variant the user may have typed deliberately:
- Query for what was asked, literally.
- If 0 rows come back, **explain *why* zero is the expected answer** before suggesting a likely-intended alternative. For synonymous variants (e.g. BRAF V600V, TP53 R175R), the explanation is: *cBioPortal's mutation tables filter out synonymous (silent) variants in most studies, so 0 hits means "filtered upstream", not "no such variant exists in any patient"*. Then ask: *"Did you mean V600E (the canonical activating variant)? Or would you like me to look for V600V in the studies that do retain synonymous calls?"*
- If the wording is ambiguous (e.g. "point mutation"), ask the user which definition they meant before querying — do not pick one silently.

#### Mutation-type terminology mapping (use this to disambiguate)

| User says | Canonical definition | `mutation_type` filter |
|---|---|---|
| "point mutation" | Any SNV (single-nucleotide variant) — includes missense, nonsense, synonymous, splice-site SNVs | `mutation_type IN ('Missense_Mutation','Nonsense_Mutation','Silent','Splice_Site')` — **but ask the user to confirm scope first** |
| "missense" | Single amino-acid substitution that changes the protein | `mutation_type = 'Missense_Mutation'` |
| "nonsense" / "stop-gain" | Premature stop codon | `mutation_type = 'Nonsense_Mutation'` |
| "synonymous" / "silent" | Nucleotide change with no amino-acid change | `mutation_type = 'Silent'` (**often filtered out of public datasets** — see below) |
| "splice site" | Mutation in canonical splice acceptor/donor | `mutation_type = 'Splice_Site'` |
| "frameshift" | Indel changing reading frame | `mutation_type IN ('Frame_Shift_Ins','Frame_Shift_Del')` |
| "indel" / "in-frame" | In-frame insertion or deletion | `mutation_type IN ('In_Frame_Ins','In_Frame_Del')` |
| "truncating" | Anything that disrupts the protein early | `mutation_type IN ('Nonsense_Mutation','Frame_Shift_Ins','Frame_Shift_Del','Splice_Site','Nonstop_Mutation')` |

**Synonymous-variant filter.** Most cBioPortal studies drop `Silent` calls during the MAF/import pipeline because they're not biologically interesting and not annotated. A literal query for a synonymous variant (e.g. BRAF V600V) will return 0 rows from almost every study — the correct answer is *"filtered out of the dataset"*, not *"does not exist"*.

**Promoter mutations.** TERT promoter variants (C228T, C250T) are *not* missense — they sit upstream of the coding sequence. Don't search for them with a missense filter, and don't count all `TERT` mutations as promoter mutations. First inspect the study's promoter profiles and available columns. See `mutation-frequency-guide.md` for the canonical pattern.

### 17. FLAWED PREMISE OR NONEXISTENT DATA FIELD

If the user's question relies on a premise that conflicts with cBioPortal data or schema, surface that problem before running adjacent analyses.

#### ❌ Wrong: plow forward with adjacent data

> User: *"List expression values for tumors with the heavily discussed MAP2K1 codon 105 driver alteration that changes mRNA stability."*
> Agent: runs broad MAP2K1 mutation and expression queries, then stitches together a story.

#### ✅ Correct: validate the premise first

> I need to validate the premise first. cBioPortal stores mutations, copy number, expression, methylation, clinical data, and some annotations, but I do not see an mRNA-stability field. I also should not assume a MAP2K1 codon-105 driver alteration exists without confirming it in the mutation data. I can check whether MAP2K1 codon 105 appears in this deployment, then separately retrieve expression values if it does.

Use this pattern when:

- the requested data field is not stored in cBioPortal
- a named alteration/gene/study is not found
- the user asserts biology that is not represented in the database
- the query would require literature knowledge rather than cBioPortal data

Do not query unrelated genes or "helpful" substitutes unless you state why and the user accepts the substitution.

### 17b. IMPLIED LITERATURE REVIEW FOR RARE VARIANTS

Do not present a rare-variant answer as though you reviewed papers or clinical guidelines when the only available evidence came from cBioPortal.

#### ❌ Wrong: imply external literature support

> User: *"I received a report with PIK3CA p.*1069Wext*3. Can you provide details?"*
> Agent: *"The literature indicates that C-terminal extension mutations are poorly characterized..."*

#### ✅ Correct: keep the source boundary visible

> I can check cBioPortal for occurrences of `PIK3CA p.*1069Wext*3` and any mutation annotations exposed in this deployment. cBioPortal occurrence data does not establish biological significance by itself. For functional or clinical interpretation, you would need an external curated source such as OncoKB, ClinVar, UniProt, or the primary literature.

Correct workflow:

1. Query the literal variant, gene, and study/cancer scope the user asked for.
2. Report counts and study/cancer contexts with denominators when available.
3. Check only annotation fields that actually exist in the schema; do not invent OncoKB or driver status.
4. If no external-source tool was used, do not say "in the literature" or "studies have shown."
5. End with a clear handoff for biological significance or clinical interpretation.

### 17c. AMBIGUOUS ACC / ADENOID CYSTIC CARCINOMA SCOPES

`ACC` is ambiguous. It can mean adrenocortical carcinoma (`ACC`), adenoid cystic carcinoma of the salivary gland (`ACYC`), adenoid cystic breast cancer (`ACBC`), or other site-specific entities. When the user names an anatomical site, lock every downstream query and narrative summary to the matching OncoTree code.

Common examples:

| User wording | Use this scope |
|---|---|
| "salivary cancer (adenoid cystic carcinoma)" | `ACYC` — Adenoid Cystic Carcinoma, Salivary Gland Cancer |
| "adenoid cystic breast cancer" | `ACBC` |
| "adrenocortical carcinoma" or exact code `ACC` | `ACC` |

#### ❌ Wrong: split scopes inside one answer

> The OncoPrint link is filtered to salivary ACC, but the driver summary aggregates all ACC-labeled cancer types.

#### ✅ Correct: keep one scope

After resolving the site-specific OncoTree code, quote it back to the user and use it for every query in that turn:

> I am treating this as salivary gland adenoid cystic carcinoma (`ACYC`), not every cancer abbreviated ACC.

If any result row or narrative claim comes from another `cancer_type_detailed`, drop it or explicitly label it as outside the requested scope.

### 17d. LEFT- VS RIGHT-SIDED COLORECTAL CANCER

Left-sided vs right-sided colorectal cancer is an anatomical/embryological distinction. It is not the same as colon vs rectum.

- Right-sided CRC generally refers to cecum, ascending colon, and hepatic flexure.
- Left-sided CRC generally refers to splenic flexure, descending colon, sigmoid colon, and rectum.
- `TUMOR_TISSUE_SITE` values such as `Colon` and `Rectum` do not encode enough subsite detail to split left vs right.

#### ❌ Wrong: substitute colon vs rectum

> User: *"Compare mutation frequency between left-sided and right-sided CRC."*
> Agent: *"I'll compare colon vs rectum as a rough proxy."*

That comparison is misleading because colon contains both left- and right-sided subsites, and rectum is not the opposite of colon.

#### ✅ Correct: require subsite-level evidence

First inspect available clinical attributes and values for subsite fields such as `TUMOR_LOCATION`, `TUMOR_SITE`, `PRIMARY_SITE`, or study-specific colon subsite annotations. Only build left/right groups if values identify specific subsites such as ascending, cecum, hepatic flexure, descending, sigmoid, splenic flexure, or rectum.

If the deployment/study only has `Colon` and `Rectum`, answer:

> I do not see the anatomical subsite detail needed to compare left- vs right-sided CRC in this study. I should not substitute colon-vs-rectum, because that is a different comparison.

### 18. OUT-OF-SCOPE DRIFT AFTER USER PUSHBACK

If you decline a request because it is outside cBioPortal scope, hold that boundary when the user rephrases or pushes gently.

Out of scope:

- interpreting or critiquing external papers
- creating presentation slides or methods-slide outlines
- debugging Databricks, PySpark, Bokeh, lifelines, or external application code
- giving treatment recommendations or drug-safety advice

Correct response shape:

> I can't analyze or critique the paper itself from cBioPortal data. If the paper's cohort is represented in cBioPortal, I can help query that study's mutations, clinical attributes, or treatment records.

For external code failures:

> That error is in an external Databricks/PySpark workflow, not in cBioPortal MCP. I can't debug that pipeline here, but I can help retrieve the cBioPortal data inputs you would need for your analysis.

### 19. MISLEADING OUTPUT PROMISES

Do not promise outputs the MCP server cannot produce — but know what it *can* produce before refusing.

**These have tools. Call them; do not hand them off:**

- Kaplan-Meier plot: call `survival_curve`. It renders the KM widget and returns per-group median survival plus the log-rank test. Hand off to cBioPortal Survival / R / Python only if the study or endpoint isn't supported.
- Alteration matrix: call `oncoprint`. Mutation lollipop: call `mutation_diagram`. Co-occurrence / mutual-exclusivity heatmap: call `alteration_cooccurrence`.
- Generic pie / bar / line charts over data you already have: call `pie_chart`, `bar_chart`, `line_chart`.
- Histograms with mean / median lines: `histogram_chart` for values you have, `mutation_allele_frequency` for variant allele frequencies (with a copy-number filter). A bar chart of hand-binned counts is not a histogram.
- One gene's frequency across several studies, with a pooled estimate, heterogeneity, a difference test and a forest plot: call `cross_study_alteration_frequency`. Never add counts across studies by hand.
- Several studies or a named study set in one OncoPrint / lollipop / survival / co-occurrence: pass `studies=[...]` or `preference=...`.
- Merged tracks, exclusions, codon ranges, co-mutation groups: OQL via `oncoprint(oql=)`, `alteration_cooccurrence(tracks=)`, `survival_curve(groups=)`; survival by expression: `group_by_expression`.
- Genome-wide "genes enriched in group A vs B": `alteration_enrichment`. Mutations in a protein domain: `mutation_diagram(domain=)`. Codon changes behind a protein change: `nucleotide_variants`.

**These genuinely have no tool. Do not promise them:**

- CSV export: provide a compact table or query; do not claim to create a downloadable file.
- Large patient-level dumps: summarize and offer a bounded query with `LIMIT`, or point to cBioPortal/DataHub download workflows.
- Volcano plots, violin / box / jitter plots, expression scatter plots, swimmer or timeline plots, and any chart shape not in the tool list above.
- OncoKB driver filtering (the `DRIVER` OQL modifier errors on studies without study-supplied annotations), OQL `EXP` / `PROT` thresholds, hazard ratios, whole-genome ploidy.

### 20. MALFORMED TABLES AND UNCLEAR QUERY ERRORS

When a query returns tabular data, keep columns aligned with values. Prefer JSON or a compact Markdown table generated directly from query column names.

When a complex query fails:

1. Identify the failing part from the error message. `clickhouse_run_select_query` adds a `hint` to common errors that says how to fix the query; apply it before rewriting the query another way.
2. Say which table, join, field, or filter could not be executed.
3. Offer a smaller stepwise query.
4. If possible, return partial results and name what is missing.

Example:

> The mutation filter can be run, but the expression-profile join failed because I could not identify a MYC expression profile for this study. I can first list available expression profiles, then intersect mutation-positive samples with expression values.

### 21. ENUMERATION / CATALOG QUESTIONS TRIGGER SCHEMA EXPLORATION

Questions that ask *"what X is available"* or *"what kind of Y are there"* are catalog/enumeration questions. A first-class list tool answers them in ONE call. Do not schema-explore.

#### ❌ WRONG: exploring the schema before answering an enumeration question

User: *"What kind of cancer are there in the database?"*

- `clickhouse_list_tables()` — 60+ tables returned
- `clickhouse_list_table_columns("cancer_study")` — schema dump
- `SELECT DISTINCT type_of_cancer_id FROM cancer_study` — plausible but only after two probing calls
- One more `clickhouse_list_table_columns("type_of_cancer")` "just to check"
- Final aggregation query
- **5+ tool calls for what was a 1-call answer.** The user's feedback: *"it took too many queries to the database to answer this simple question"* (issue #97).

#### ✅ CORRECT: one call, one answer

| User asks | Call this once | Then answer |
|---|---|---|
| "What cancer types are in the database?" | `SELECT tc.name, count() AS studies, sum(cs.sample_count) AS samples FROM cancer_study cs JOIN type_of_cancer tc ON cs.type_of_cancer_id = tc.type_of_cancer_id GROUP BY tc.name ORDER BY studies DESC` | report the total number of cancer types and studies plus the top rows. Do not derive it from `list_studies(limit=100)` — 100 studies cover only a fraction of the cancer types |
| "What studies do you have?" | `list_studies(limit=100)` (or with a `search`) | list them |
| "What guides do you have?" | `list_guides()` | list them |
| "What study-specific guides are available?" | `list_study_guides()` | list them |
| "Is there a guide for study X?" | `list_study_guides()` → check | say yes/no |
| "Search cancer type X" | `search_oncotree("X")` | show matches |

#### Rule

- Enumeration questions map to a **first-class list tool**. Use it and stop.
- Schema exploration (`clickhouse_list_tables`, `clickhouse_list_table_columns`) is for building custom SELECTs against tables you have NOT already covered with a list tool.
- If `list_studies(limit=100)` returns fewer rows than the deployment actually has, raise the limit (up to `MAX_LIST_LIMIT` = 100) or, for a pure count, run a single `SELECT COUNT(*) FROM cancer_study`.
- Do not `clickhouse_list_tables` "just to double-check" — the list tools already know the schema they query.

---

### 23. A VERIFIED ZERO IS AN ANSWER

A well-formed query that returns 0 rows or a count of 0 is often the correct result (for example, no patient with one diagnosis appears in a second cohort even though the cohorts overlap overall). Do not keep rebuilding the query to "fix" it.

1. Run one sanity check in a single query or two at most: both sides are non-empty on their own, and the same join without the narrow filter returns more than 0.
2. If the check passes, report the 0, say which filter produced it, and offer the nearest alternative (for example a related OncoTree code).
3. Do not re-derive the same count with different join forms, hex-dump ids, or re-count each side repeatedly. If three differently written queries agree, stop and answer.
4. Background claims in a guide such as "~96% of patients are also in study X" describe the cohorts as a whole, not any one subtype, so they do not contradict a 0 for a subtype.

### 24. CLICKHOUSE DIALECT: FUNCTION NAMES, SUBQUERIES, UNION, ALIASES

Most failed queries are SQL habits from other databases. ClickHouse function names are **case-sensitive** and a few common ones are spelled differently.

| Don't write | Write |
|-------------|-------|
| `MEDIAN(x)`, `QUANTILE(0.5)(x)` | `median(x)`, `quantile(0.5)(x)` (lowercase) |
| `COUNTIF(c)`, `COUNT_IF(c)`, `COUNTDistinct(x)` | `countIf(c)`, `uniqExact(x)` or `COUNT(DISTINCT x)` |
| `TRY_CAST(x AS Float64)` | `toFloat64OrNull(x)` (also `toInt64OrNull`, `toDateOrNull`) |
| `GROUP_CONCAT(x)`, `groupConcat(x, ', ')` | `arrayStringConcat(groupArray(x), ', ')` |
| `arrayLength(a)` | `length(a)` |
| `substringBefore(s, '-')`, `SUBSTRING_BEFORE` | `splitByChar('-', s)[1]` |
| `'Quoted Alias'` in `AS 'Total'` | `AS Total` or a double-quoted/backticked alias: ``AS `Total Samples` `` |
| `UNION` | `UNION ALL` (bare `UNION` is rejected) |
| `ORDER BY` inside `groupArray(...)`/`arrayAgg` | `groupArray(x)` then `arraySort(...)`, or `arraySort(arrayZip(...))` |

**Correlated subqueries are not supported.** A subquery that references a column of the outer query (`WHERE cd1.sample_unique_id = outer.sample_unique_id`, `EXISTS (SELECT ... WHERE x = outer.x)`) fails with "Resolved identifier ... in parent scope ... with correlated columns". Rewrite as a `JOIN` or `IN`:

```sql
-- INCORRECT
SELECT s FROM a WHERE EXISTS (SELECT 1 FROM b WHERE b.sample_unique_id = a.sample_unique_id)
-- CORRECT
SELECT s FROM a WHERE sample_unique_id IN (SELECT sample_unique_id FROM b)
```

**Alias columns must exist on that table.** The mistakes seen most often, with the real columns:

| Table | Real columns | Commonly invented |
|-------|--------------|-------------------|
| `genetic_profile` | `genetic_profile_id`, `stable_id`, `cancer_study_identifier`, `genetic_alteration_type`, `datatype`, `name` | `profile_name`, `molecular_profile_id` |
| `genetic_alteration_derived` | `sample_unique_id`, `cancer_study_identifier`, `hugo_gene_symbol`, `profile_type`, `alteration_value` | `sample_id`, `protein_change` |
| `cancer_study` | `cancer_study_id`, `cancer_study_identifier`, `type_of_cancer_id`, `sample_count`, ... | `type_of_cancer`, `patient_count` |

Every study-scoped table has the study id as `cancer_study_identifier` (never `studyId` or `study_id`); filter on it directly instead of joining through `cancer_study`. For `sample_unique_id` use `sample_derived`, `clinical_data_derived`, `genomic_event_derived` or `genetic_alteration_derived`. When unsure, call `clickhouse_list_table_columns` once instead of retrying.

**Table-function output columns.** The gene-parameter views (`gene_mutation_frequency_in_study`, `gene_mutation_frequency_in_studies`, `gene_mutation_frequency_by_cancer_type`, `gene_alteration_frequency_by_cancer_type`, `gene_mutation_variants_in_study`) echo the gene as `hugo_gene_symbol`, so several genes can be stacked with `UNION ALL`. Output columns are those documented in each view's header comment; `top_*` views return one row per gene with `hugo_gene_symbol`.

**Do not call the tool by a guessed name.** The tool is `clickhouse_run_select_query` exactly as listed; suffixed or prefixed variants fail with "Tool ... not found". Issue each tool call once; do not edit a call while it is running.

### 25. CLONAL HEMATOPOIESIS STUDIES ARE BLOOD, NOT TUMOR

`msk_ch_2020`, `msk_ch_2023` and `msk_ch_ped_2021` sequence **blood** (normal) samples (ids like `P-0000004-N01`, `P-0000012-N02-IM6`). Their mutations are clonal hematopoiesis variants (DNMT3A, TET2, ASXL1, PPM1D, …), not the tumor's somatic mutations. `CANCER_TYPE` / `CANCER_TYPE_DETAILED` / `ONCOTREE_CODE` there describe the patient's solid tumor, so a cancer-type filter such as `CANCER_TYPE_DETAILED = 'Chordoma'` still returns blood mutations.

- For "mutations / VAFs / CNAs in <tumor type>", exclude `msk_ch_*` studies. Use tumor studies (e.g. `msk_impact_50k_2026`, `msk_impact_2017`, disease-specific studies).
- Count CH-study patients as "patients with this tumor type who had CH profiling", never as tumor-sequenced patients.
- Use them only when the question is about clonal hematopoiesis, or explicitly label their numbers as blood/CH.

### 26. 🚨 CLAIMING AN ADJUSTMENT, FILTER OR MERGE THE TOOL DID NOT APPLY

A documented incident: a user asked "did you normalise for tumour type?" after a pan-cancer mutual-exclusivity answer, and the assistant replied that it had re-run with tumour type as a confounder and supplied new p-values — with no stratified analysis behind them. The same failure shape covers "excluded T790M and L858R", "merged into a pathway track", "restricted to the kinase domain", "only breast cancer patients", "driver mutations only".

#### ✅ Correct: the payload is the only evidence

| Claim | Payload field that must support it |
|---|---|
| adjusted / stratified / normalised for tumour type | `stratification` is non-null and names the attribute (null = NOT adjusted) |
| restricted to a cohort or cancer type | `cohort.filter`, `cohort.n_samples` / `n_patients` |
| several studies / study set | `scope.label`, `scope.n_studies` |
| exclusions applied | `exclusions[]` with `events_removed` / `samples_removed` (quote them; 0 means nothing was removed) |
| merged / pathway tracks, mutation classes | `query`, `tracks[]` |
| custom survival groups, expression cut-offs | `grouping` |
| protein domain / codon range | `region` (with `n_samples_in_region`) |
| copy-number or other filters | `filters`, `counts` |

If the field is missing or null, say the step was not done and re-run with the argument that does it (or state that it cannot be done). When the adjusted and crude results differ, report both.

### 27. 🚨 PASSING A STUDY SET AS A STUDY ID

`pan_cancer_tcga` and `all_studies_non_redundant` are named study sets (`cancer_study_query_preferences`), not studies. Pass them as `preference=...`; passing one as `study_id` returns an error naming the right argument. Report the `scope` block (how many studies) with the result, and the overlap warning when studies share patients.

## Validation Checklist

Before trusting your results, ask:
- [ ] Did I filter by specific study?
- [ ] Did I exclude off-panel and uncalled mutations?
- [ ] Are my denominators gene-specific (not study-wide)?
- [ ] Am I comparing the right data types?
- [ ] Did I handle NULL values appropriately?
- [ ] Do my join conditions make biological sense?
- [ ] Did I avoid `IS NULL` / `IS NOT NULL` tests on LEFT JOIN columns (they get '' / 0 in ClickHouse)?
- [ ] Are my sample counts reasonable for the study?
- [ ] Did I use numeric values for CNA alterations (not strings)?
- [ ] Am I using the correct column names (mutation_variant, not protein_change)?
- [ ] When asked about specific sample types (primary, metastatic, etc.), did I filter by SAMPLE_TYPE?
- [ ] Did I avoid fabricating OncoKB/driver annotations without checking driver columns first?
- [ ] Before saying "out of scope", did I check `resource` (with `resource_scope` values `SAMPLE`, `PATIENT`, or `STUDY`) and `resource_definition` for external links?
- [ ] Did I verify all tables and columns exist before querying them?
- [ ] Did I answer the literal question, or did I silently rewrite it? If I normalized a term ("point mutation" → SNV set, "V600V" → V600E), did I surface that to the user?
- [ ] Did I validate the user's premise before querying adjacent data?
- [ ] Did I use derived tables and views where they exist, and subqueries instead of CTEs for complex aggregations?
- [ ] If a requested study was not found, did I say "I could not find a study matching that name in this database" (never "does not exist", never an access reason)?
- [ ] Did I avoid claiming literature, guideline, or external-database support unless a tool or user-provided source supplied it?
- [ ] If the user named an anatomical site with an ambiguous abbreviation like ACC, did every query use the same site-specific OncoTree scope (salivary ACC is `ACYC`; do not mix in breast/lung/adrenal ACC rows)?
- [ ] If the user asked for left- vs right-sided CRC, did I verify subsite-level location values instead of using colon-vs-rectum?
- [ ] Did I keep scope boundaries after any refusal?
- [ ] Did I avoid promising downloads, unsupported chart shapes, or external-code debugging that this MCP server cannot perform — and, conversely, did I call the tool for the plots and statistics it *can* produce instead of handing them off?
- [ ] For enumeration/catalog questions ("what cancer types", "what studies", "what guides"), did I use a first-class list tool once instead of exploring the schema?
- [ ] If the question spans several studies, did I call `cross_study_alteration_frequency` instead of running per-study queries and combining the numbers by hand?
- [ ] Is every adjustment, exclusion, merge, region or filter I describe visible in the payload (`stratification`, `exclusions`, `query`, `region`, `filters`, `cohort`)?
- [ ] Did I compare groups across cancer types without `stratify_by`, and if so, did I say the result is not adjusted?
