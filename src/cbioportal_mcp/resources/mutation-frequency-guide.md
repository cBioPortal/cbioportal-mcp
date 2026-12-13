# Mutation Frequency Analysis Guide

## Reporting Mutation Frequencies
- Report raw counts and percentages: `frequency = (altered_samples / total_profiled_samples) × 100`
- For quick frequency lookups, **prefer the TCGA Pan-Cancer Atlas study first**, then offer to expand to other studies
- When reporting across multiple studies, show **ranges** (e.g., "TP53 is mutated in 30–60% of samples") rather than a single average
- **NEVER** sum mutation events across studies to compute an aggregate frequency — this can exceed 100% due to double-counting
- Warn users that samples may overlap across cohorts (e.g., MSK studies may share patients)
- **For one gene across named studies** ("in MSK-CHORD and TCGA", "in all lung adenocarcinoma studies") call `cross_study_alteration_frequency` — one row per study with its own panel-aware denominator, a random-effects pooled estimate, heterogeneity and a difference test. See [Across named studies](#across-named-studies-cross_study_alteration_frequency). Do not write per-study queries and combine the numbers by hand.
- **Clonal hematopoiesis studies (`msk_ch_*`) sequence blood, not tumor.** Exclude them from tumor mutation, VAF and CNA questions even when their `CANCER_TYPE` matches; see `cbioportal://common-pitfalls#25`.
- **Choose and state the counting unit** from the question: patients when it asks about patients, samples when it asks about samples or for a mutation/alteration frequency (what the portal and the frequency views report).
- **For "across cancer types" questions**, jump to the [Cross-Cancer-Type Mutation Frequency](#cross-cancer-type-mutation-frequency) section below — there is one correct recipe and several common wrong ones.

## Counting Unit: Samples vs Patients

The unit depends on the question. Decide whether it is samples or patients and state that choice in the answer.

| User wording | Counting unit |
|--------------|---------------|
| "prevalence", "rate", "fraction of patients", "patients with", "how many patients" | Patient-level: `COUNT(DISTINCT patient_unique_id)` |
| "samples", "specimens", "biopsies", "mutation frequency", "altered in X%", sample-level cohort composition | Sample-level: `COUNT(DISTINCT sample_unique_id)`, as the portal and the frequency views count |
| Ambiguous ("how common is") | Pick the unit that fits the question, say which one you used, and give the other when it differs materially (multi-sample patients) |

### Cross-study sample-count caveat

When an answer touches more than one study and reports a sample count, prepend a one-line caveat:

> Sample IDs are unique within cBioPortal study prefixes, not guaranteed biological-sample identifiers across studies; overlapping cohorts can count the same patient/sample more than once.

Prefer one of these safer approaches:

- Use a shipped `cancer_study_query_preferences` cohort such as `pan_cancer_tcga` or `all_studies_non_redundant`.
- Restrict to one named study.
- Aggregate by `patient_unique_id` when the biological question is patient prevalence.

## STOP rule: a frequency above 100% means your query is wrong

If your query returns a frequency over 100%, **do not try to debug or explain the data inconsistency to the user**. The cause is always one of these query bugs:

- Summing mutation events instead of `COUNT(DISTINCT sample_unique_id)` for the numerator
- Using a study-wide sample count as the denominator instead of the gene-specific profiled count
- Cross-study aggregation where the same biological sample appears under multiple `sample_unique_id` values (e.g., MSK-IMPACT and MSK-CHORD share patients)
- **Counting profiled samples from named panels only, without a WES branch.** WES samples are on the `WES` panel, which named-panel coverage (`mutation_panel_gene_coverage`) excludes, so leaving out `mutation_wes_coverage` silently drops WES-sequenced samples from the denominator while the numerator (from `genomic_event_derived`) still counts their mutations. Always union with `mutation_wes_coverage` (or include WES samples some other way) — see the Cross-Cancer-Type recipe below.

Rewrite the query using one of the canonical patterns below (either single-study or the [Cross-Cancer-Type](#cross-cancer-type-mutation-frequency) recipe). Do **not** loop on diagnostic queries trying to attribute the >100% to "data inconsistencies" — there are none.

## Promoter and Non-Coding Mutation Questions

When the user mentions "promoter", "non-coding", `C228T`, `C250T`, `-124C>T`, `-146C>T`, or "TERT promoter", do not treat the question as "all mutations in the gene."

TERT promoter mutations are a common special case:

- `C228T` corresponds to `-124C>T` in the TERT promoter.
- `C250T` corresponds to `-146C>T` in the TERT promoter.
- These are upstream promoter alterations, not protein-coding amino-acid substitutions.
- They may live in promoter-specific mutation profiles or be flagged differently from coding variants depending on the study.

### Required Workflow

1. Inspect available molecular profiles / columns for the study before querying.
2. Look for promoter-specific profiles or fields before falling back to `genomic_event_derived`.
3. If using `genomic_event_derived`, filter to promoter/non-coding records explicitly. Do not report all `TERT` mutation records as promoter mutations.
4. If the needed promoter fields/profiles are absent in the deployment, say so and do not substitute coding mutations.

Schema exploration pattern:

```sql
SELECT DISTINCT
    cancer_study_identifier,
    genetic_profile_id,
    genetic_alteration_type,
    datatype,
    name
FROM genetic_profile
WHERE cancer_study_identifier = 'your_study_id'
  AND (
      lower(genetic_profile_id) LIKE '%promoter%'
      OR lower(name) LIKE '%promoter%'
  )
ORDER BY genetic_profile_id;
```

If promoter data is present, inspect exact mutation fields before counting:

```sql
SELECT *
FROM genomic_event_derived
WHERE cancer_study_identifier = 'your_study_id'
  AND hugo_gene_symbol = 'TERT'
LIMIT 20;
```

Then use only columns that actually encode promoter/non-coding status, genomic position, or the canonical promoter alleles. If no such columns exist, answer that this deployment does not expose enough promoter-specific fields for the requested count.

### Answer Pattern

> I treated this as a promoter-mutation question, not an all-TERT-mutation question. I only counted records from promoter-specific data/fields. Coding TERT mutations are excluded.

If promoter data cannot be identified:

> I found TERT mutation records, but I do not see promoter-specific fields or profiles needed to distinguish C228T/C250T promoter mutations in this deployment. I should not report all TERT mutations as promoter mutations.

## Cross-Cancer-Type Mutation Frequency

When the user asks about a gene "across cancer types" or "in different cancers", look up the right cohort in **`cancer_study_query_preferences`** and group by the per-sample `CANCER_TYPE` clinical attribute. Never hand-pick study lists yourself.

### Pick the preference that matches the question

`cancer_study_query_preferences` is a `(preference_name, cancer_study_identifier, notes)` lookup. A preference can resolve to many studies (a cohort) or a single study (a recommended cohort for a specific question type). The set of preferences depends on which SQL files this deployment loaded — discover what's available with:

```sql
SELECT preference_name, COUNT(*) AS studies, any(notes) AS notes
FROM cancer_study_query_preferences
GROUP BY preference_name
ORDER BY preference_name;
```

Preferences shipped with the cBioPortal-public deployment (others may differ):

| `preference_name`           | Studies | When to use |
|-----------------------------|---------|-------------|
| `pan_cancer_tcga`           | 32      | **Default for "across cancer types" questions** — including ones phrased as "all cancer types." TCGA PanCancer Atlas uses one consistent `CANCER_TYPE` label per study with balanced sample sizes (hundreds per type), so each cancer type gets one bucket with a meaningful denominator. Canonical published reference dataset. |
| `large_genomic_cohort`      | 1       | `msk_impact_50k_2026`. Genomic-pattern questions (mutation frequency, co-occurrence) where statistical power matters more than cross-deployment portability. |
| `treatment_outcomes`        | 1       | `msk_chord_2024`. Treatment / outcomes questions — pulls treatment context from `clinical_event_derived` (see `treatment-guide`). |
| `all_studies_non_redundant` | 242     | **Only when the user explicitly asks for broader-than-TCGA coverage or for non-TCGA studies specifically.** Big footgun: `CANCER_TYPE` strings are NOT normalized across studies, so the same disease appears under multiple labels (e.g. "Ovarian Cancer" / "Ovarian Carcinoma" / "Ovarian Epithelial Tumor"; "Lung Adenocarcinoma" from one small specialty study vs "Non-Small Cell Lung Cancer" from TCGA + GENIE). Denominators per row vary by orders of magnitude. Frequencies in small per-label buckets are not representative biology — they're artifacts of how that study chose to label its samples. Always warn the user when reporting from this cohort. |

If a preference is missing from this deployment, the discovery query above will tell you what's available — don't hand-pick study lists; ask the user which cohort they want.

Do **not** combine MSK studies (`msk_impact_*`, `msk_chord_*`, `genie_public`) into one query — their `sample_unique_id`s differ but the underlying patients overlap, which inflates counts. Pick one preference.

### Canonical recipe — parameterized view

The whole recipe is wrapped in a parameterized view. The agent's "canonical" query is one line:

```sql
SELECT *
FROM gene_mutation_frequency_by_cancer_type(
    preference = 'pan_cancer_tcga',  -- default; see preference table above for when to switch
    gene       = 'TP53'
)
ORDER BY frequency_pct DESC;
```

Returns `(cancer_type, altered_samples, profiled_samples, frequency_pct)` for every cancer type with ≥ 50 profiled samples for the gene in the cohort. The recipe works identically whether the preference resolves to 1 study or 242.

The view is defined in `sql/4-mutation-frequency-views.sql` and handles the WES-vs-named-panel split internally (see "Why this works" below). The agent should prefer this view for any "gene X across cancer types in cohort Y" question instead of writing the JOIN chain by hand.

### Variant: a single named study (`gene_mutation_frequency_in_study`)

Use when the user names a specific study by id and that study isn't part of a shipped preference. Returns one row per cancer type with ≥ 50 profiled samples — typically one row for single-cancer-type studies (`brca_metabric`, `lung_msk_2017`, ...) and one row per cancer type for multi-cancer-type studies (`msk_chord_2024`).

```sql
SELECT *
FROM gene_mutation_frequency_in_study(
    study = 'brca_metabric',
    gene  = 'TP53'
)
ORDER BY frequency_pct DESC;
```

Same WES-aware denominator handling as the cohort view.

### Variant: a handful of named studies (`gene_mutation_frequency_in_studies`)

**Prefer `cross_study_alteration_frequency` for this shape** (next section): it keeps the studies separate, filters each to a cancer type by OncoTree code, checks for shared patients, and pools with a random-effects model. Use this view only as a raw-SQL cross-check of the merged bucket.

Use when the user names two or more studies that aren't a shipped preference and aren't worth defining one for — e.g. *"TP53 in METABRIC and TCGA Pan-Cancer Atlas breast"*. Takes an `Array(String)` of study ids:

```sql
SELECT *
FROM gene_mutation_frequency_in_studies(
    studies = ['brca_metabric', 'brca_tcga_pan_can_atlas_2018'],
    gene    = 'TP53'
)
ORDER BY frequency_pct DESC;
```

**You are responsible for non-overlap.** Sample IDs are study-prefixed (`<study_id>_<sample.stable_id>`), so the same physical sample appearing in two studies under different IDs WILL be double-counted by this view and produce a frequency that's higher than reality. The shipped preferences (`all_studies_non_redundant`, `pan_cancer_tcga`) are vetted to be non-overlapping; ad-hoc lists are not. If you can't vouch for non-overlap, fall back to the single-study view or a shipped preference.

### Across named studies (`cross_study_alteration_frequency`)

When the user names two or more studies, or asks for one cancer type "across all studies", do not write per-study queries and combine the numbers yourself. Call the tool:

```
cross_study_alteration_frequency(
    gene="TP53",
    studies=["msk_chord_2024", "luad_tcga_pan_can_atlas_2018"],   # ids from list_studies, and/or
    preference="all_studies_non_redundant",                        # a cancer_study_query_preferences set
    cancer_type="LUAD",        # OncoTree code from search_oncotree; matched per sample on ONCOTREE_CODE
    unit="sample",             # or "patient" for prevalence / fraction-of-patients wording
)
```

What comes back and how to report it:

- `studies[]` — one row per study: `samples` and `patients` counts (cohort / profiled / altered), `frequency_pct` with a Wilson 95% `ci95`, the study's `panels`, and a `status`. **These rows are the headline.** `not_covered` means the gene is not on that study's panels (0 profiled — never report it as 0%); `below_min_profiled` and `overlap` rows are shown but excluded from pooling.
- `pooled` — a DerSimonian–Laird random-effects meta-analytic proportion with `ci95` over the included, non-overlapping studies. Report it *as* a pooled estimate with its CI and `heterogeneity.i2_pct`. It is not `SUM(altered) / SUM(profiled)`; those crude totals are returned as `n_altered` / `n_profiled` only so you can show them, labelled as such.
- `difference_test` — whether the studies differ (k×2 chi-square, or Fisher's exact for two small studies). Quote `p_value` from the payload; never compute one.
- `overlap` — studies that share patients (`msk_chord_2024` sits inside `msk_impact_50k_2026`; the four TCGA releases of one cohort share patients). The smaller study is kept out of the pooling and named in `warnings`; its per-study row is unaffected.
- `warnings` / `notes` — carry them into the answer, especially the heterogeneity warning (it lists the design differences: panels vs WES, metastatic vs primary) and "spans N cancer types" when no `cancer_type` was given.

Resolve the inputs first: `search_oncotree` for the code (the tool also accepts the exact OncoTree name), `list_studies` for ids. "TCGA" for one disease means its `*_tcga_pan_can_atlas_2018` study; passing `luad_tcga` and `luad_tcga_pan_can_atlas_2018` together produces an overlap warning, not a pooled number. The cross-cancer-type recipes above remain the answer for "across cancer types *within* one cohort"; this tool is for "across studies". For a raw-SQL cross-check of the per-study counts (without random-effects pooling), use the parameterized view `gene_alteration_counts_per_study(studies, gene, alteration, oncotree_codes)`.

### Variant: copy-number or structural-variant alterations (`gene_alteration_frequency_by_cancer_type`)

The cohort view above filters to point mutations only. For amplifications, deep deletions, or fusions/SVs, use the generalized view that takes an `alteration` token:

```sql
SELECT *
FROM gene_alteration_frequency_by_cancer_type(
    preference = 'pan_cancer_tcga',
    gene       = 'MYC',
    alteration = 'amplification'         -- or 'deep_deletion', 'structural_variant', 'mutation'
)
ORDER BY frequency_pct DESC;
```

Numerator and denominator both switch on the `alteration` parameter:

| `alteration` token   | Counts (numerator)                              | Profiled denominator (alteration_type)  |
|----------------------|-------------------------------------------------|-----------------------------------------|
| `mutation`           | `variant_type='mutation'` AND `mutation_status != 'UNCALLED'` | `MUTATION_EXTENDED`                     |
| `amplification`      | `variant_type='cna'` AND `cna_alteration = 2`   | `COPY_NUMBER_ALTERATION`                |
| `deep_deletion`      | `variant_type='cna'` AND `cna_alteration = -2`  | `COPY_NUMBER_ALTERATION`                |
| `structural_variant` | `variant_type='structural_variant'` AND `mutation_status != 'UNCALLED'` | `STRUCTURAL_VARIANT`                    |

For `alteration='mutation'` the result equals `gene_mutation_frequency_by_cancer_type` (which is kept as the cleaner shorthand for that case).

### Variant: top-N most-mutated genes in a cohort (`top_mutated_genes_in_cohort`)

When the user asks "what are the most-mutated genes in cohort X" instead of naming a specific gene, use this view. Mirrors cbioportal-backend's `StudyViewMapper.getMutatedGenes` with the same WES-aware per-gene denominator as the gene-frequency view.

```sql
SELECT *
FROM top_mutated_genes_in_cohort(
    preference = 'pan_cancer_tcga',
    top_n      = 20
);
```

Returns `(hugo_gene_symbol, altered_samples, profiled_samples, frequency_pct, total_mutation_events)`, sorted by `altered_samples DESC` then gene symbol ASC (matching the backend's tiebreaker). Per-gene `profiled_samples` correctly reflects which samples were assayed for that gene — for targeted-panel cohorts (`large_genomic_cohort` = msk_impact_50k_2026), the denominator is samples on a panel that includes the gene; for WES cohorts (`pan_cancer_tcga`), every gene gets the same WES-sample denominator.

`top_mutated_genes_in_cohort` spans the whole preference cohort — with `pan_cancer_tcga` that is all 32 TCGA studies, not one cancer type. For one study use `top_mutated_genes_in_study`.

### Variant: top-N most-mutated genes in one study (`top_mutated_genes_in_study`)

For "top N mutated genes in study X", use this view. Same columns, ordering and WES-aware denominator as the cohort view; do not compute your own denominator.

```sql
SELECT *
FROM top_mutated_genes_in_study(
    study = 'brca_tcga_pan_can_atlas_2018',
    top_n = 5
);
-- PIK3CA 347/1066, TP53 347/1066, TTN 187, CDH1 130, GATA3 127
```

### Single-study views matching the portal's study-view charts

Each returns the portal's numbers with the correct profiled denominator — use them instead of hand-writing counts.

**`gene_mutation_variants_in_study(study, gene)`** — protein changes of one gene (the Mutations tab). Use for "most common KRAS mutation", "how often is IDH1 R132H".

```sql
SELECT * FROM gene_mutation_variants_in_study(study = 'luad_tcga_pan_can_atlas_2018', gene = 'KRAS');
-- G12C 70/566 = 12.4%, G12V 40 (7.1%), G12D 20 (3.5%), G12A 17
```

Columns: `mutation_variant` (protein change), `mutation_type`, `altered_samples`, `profiled_samples` (samples profiled for the gene, same on every row), `frequency_pct`, `total_mutation_events`.

**`top_cna_genes_in_study(study, top_n)`** — the CNA Genes table: genes ranked by samples with AMP (+2) or HOMDEL (−2).

```sql
SELECT * FROM top_cna_genes_in_study(study = 'gbm_tcga_pan_can_atlas_2018', top_n = 20);
-- CDKN2A HOMDEL 322/575 = 56.0%, CDKN2B HOMDEL 317, EGFR AMP 255/575 = 44.3%, MTAP HOMDEL 244
```

Columns: `hugo_gene_symbol`, `cytoband`, `cna_type` (`AMP` / `HOMDEL`; a gene can appear once per type), `altered_samples`, `profiled_samples` (samples profiled for discrete CNA in that gene, panel-aware), `frequency_pct`. Neighbouring genes in one amplicon/deletion (CDKN2A, CDKN2B, MTAP; EGFR, EGFR-AS1) appear as separate rows.

**`gene_cna_distribution_in_study(study, gene)`** — every discrete CNA level for one gene (the per-gene CNA chart), including gains, shallow deletions and diploid, which `genomic_event_derived` does not store.

```sql
SELECT * FROM gene_cna_distribution_in_study(study = 'gbm_tcga_pan_can_atlas_2018', gene = 'CDKN2A');
-- Gained 20, Diploid 119, Heterozygously deleted 114, Homozygously deleted 322 (575 profiled), NA 17
```

Columns: `profile_type` (the discrete CNA profile, `gistic` or `cna`), `cna_value` (`2`..`-2`, `NA`), `cna_label`, `samples`, `profiled_samples` (samples with a value), `pct_of_profiled` (NULL on the `NA` row = study samples without a value).

**`top_sv_genes_in_study(study, top_n)`** — the Structural Variant Genes table. Each fusion counts for both partner genes.

```sql
SELECT * FROM top_sv_genes_in_study(study = 'prad_tcga_pan_can_atlas_2018', top_n = 10);
-- TMPRSS2 204/494 = 41.3%, ERG 203 (41.1%), SLC45A3 26, ACP3 14, ETV4 12
```

Columns: `hugo_gene_symbol`, `altered_samples`, `profiled_samples` (samples profiled for SVs in that gene), `frequency_pct`, `total_sv_events`.

For custom CNA/SV denominators, the coverage views `cna_panel_gene_coverage` / `cna_wes_coverage` (discrete CNA profiles only) and `sv_panel_gene_coverage` / `sv_wes_coverage` work like the mutation ones.

**`co_altered_genes_in_study(study, gene, top_n)`** — "what else is mutated in X-mutant tumors": each other gene's mutation % in X-mutant vs X-wild-type samples, ranked by the difference. See [Mutant vs Wild-Type Groups](#mutant-vs-wild-type-groups).

### Variant: Spearman correlation between two genes

Gene expression / copy-number correlation questions ("are TP53 and MYC expression correlated in METABRIC?") belong in `cbioportal://gene-expression-guide`, which covers the `genetic_alteration_derived` table and the `gene_pair_coexpression(study, gene_a, gene_b, profile_type)` view. Don't try to express expression queries through the mutation-frequency views.

### When to drop down to the expanded CTE form

For variations none of these three views cover (top-N most-mutated genes per cancer type, comparing two specific cancer types, custom alteration filters), drop down to the expanded CTE form below and adapt — but start from this CTE form, not a from-scratch JOIN chain that risks missing the WES branch:

```sql
WITH cohort AS (
    SELECT cancer_study_identifier
    FROM cancer_study_query_preferences
    WHERE preference_name = 'pan_cancer_tcga'
),
sample_cancer_type AS (
    SELECT cd.sample_unique_id, cd.attribute_value AS cancer_type
    FROM clinical_data_derived cd
    JOIN cohort c USING (cancer_study_identifier)
    WHERE cd.attribute_name = 'CANCER_TYPE'  -- or 'CANCER_TYPE_DETAILED'
),
altered AS (
    SELECT sct.cancer_type,
           COUNT(DISTINCT ged.sample_unique_id) AS altered_samples
    FROM genomic_event_derived ged
    JOIN cohort c USING (cancer_study_identifier)
    JOIN sample_cancer_type sct USING (sample_unique_id)
    WHERE ged.variant_type = 'mutation'
      AND ged.mutation_status != 'UNCALLED'
      AND ged.hugo_gene_symbol = 'TP53'  -- target gene
      AND ged.off_panel = 0
    GROUP BY sct.cancer_type
),
profiled_samples_for_gene AS (
    SELECT sample_unique_id, cancer_study_identifier
    FROM mutation_panel_gene_coverage
    WHERE hugo_gene_symbol = 'TP53'  -- same gene as above
    UNION ALL
    SELECT sample_unique_id, cancer_study_identifier
    FROM mutation_wes_coverage
),
profiled AS (
    SELECT sct.cancer_type,
           COUNT(DISTINCT p.sample_unique_id) AS profiled_samples
    FROM profiled_samples_for_gene p
    JOIN cohort c USING (cancer_study_identifier)
    JOIN sample_cancer_type sct USING (sample_unique_id)
    GROUP BY sct.cancer_type
)
SELECT a.cancer_type,
       a.altered_samples,
       p.profiled_samples,
       ROUND(a.altered_samples * 100.0 / NULLIF(p.profiled_samples, 0), 1) AS frequency_pct
FROM altered a
JOIN profiled p USING (cancer_type)
WHERE p.profiled_samples >= 50  -- suppress tiny cancer types
ORDER BY frequency_pct DESC;
```

### Why this works
- **`cancer_study_query_preferences` enforces a non-overlapping cohort.** Every shipped preference resolves to studies with no shared samples, so `COUNT(DISTINCT sample_unique_id)` doesn't double-count.
- **`CANCER_TYPE` from `clinical_data_derived`, not `type_of_cancer_id` from `cancer_study`.** Multi-cancer-type studies (MSK-CHORD, MSK-IMPACT-50k, GENIE) carry `cancer_study.type_of_cancer_id = 'mixed'`; the per-sample diagnosis lives in the clinical data. Using the clinical attribute also works uniformly for single-cancer-type studies in the same cohort.
- **WES-aware profiled denominator.** Samples on a named panel are profiled for the genes listed in `gene_panel_to_gene_derived`; WES samples are profiled for *every* gene (and `mutation_panel_gene_coverage` leaves them out so `mutation_wes_coverage` carries them). The older recipe that used only the named-panel gene lists silently dropped WES rows — producing >100% frequencies wherever WES studies contributed altered samples but no profiled samples. The two views in `sql/4-mutation-frequency-views.sql` (`mutation_panel_gene_coverage` and `mutation_wes_coverage`) encapsulate this split so every gene-frequency query gets the WES branch for free via the `UNION ALL` above.

### When to vary
- **Top-N most-mutated genes per cancer type**: drop the `hugo_gene_symbol = '…'` filter and group by `(cancer_type, hugo_gene_symbol)`. Same CTEs.
- **Comparing two specific cancer types**: filter `sct.cancer_type IN ('Cancer A', 'Cancer B')` after resolving via `search_oncotree`.
- **Treatment-related cross-cancer questions**: switch to `preference_name = 'treatment_outcomes'` and pull treatment context from `clinical_event_derived` (see `treatment-guide`).
- **Requested OncoTree subtype is absent from TCGA** (chondrosarcoma, intrahepatic cholangiocarcinoma, IDH-mutant astrocytoma, …): do **not** substitute the parent `CANCER_TYPE` (e.g. TCGA "Sarcoma" for chondrosarcoma). Switch to `preference_name = 'large_genomic_cohort'` and use `attribute_name = 'CANCER_TYPE_DETAILED'` in the CTE form above, filtering all requested subtypes in one query (e.g. IDH1 in msk_impact_50k_2026: Astrocytoma, IDH-Mutant 412/420; Oligodendroglioma, IDH-mutant, and 1p/19q-Codeleted 186/210; Chondrosarcoma 20/67 = 29.9%; Intrahepatic Cholangiocarcinoma 129/525 = 24.6%). Lower the `>= 50` threshold if a requested subtype is smaller.

### Reading the result
- **TCGA PanCan `CANCER_TYPE` merges histologies.** LUAD and LUSC both map to "Non-Small Cell Lung Cancer" (TP53: 699/1050 = 66.6% pooled vs LUAD 295/566 = 52.1%, LUSC 404/484 = 83.5%). For a single-organ question ("TP53 in lung cancer"), break down by `CANCER_TYPE_DETAILED` or run `gene_mutation_frequency_in_study` per study, and report the range.
- **Hypermutated types inflate large genes.** Frequencies of large / passenger-prone genes (ATM, BRCA2, TTN, …) are high in hypermutated types (UCEC POLE/MSI, MSI colorectal, melanoma, bladder, stomach). Say so when those types top the list; "enriched" or "significant" claims need a statistical test.

### What NOT to do
- **DO NOT** hand-build a `cancer_study_identifier IN ('luad_tcga', 'coadread_tcga', ...)` list — look it up in `cancer_study_query_preferences` so the canonical cohort definition stays consistent across queries.
- **DO NOT** UNION mutation events from many separate studies and then group by `type_of_cancer_id` — frequencies don't compose without per-cancer-type profiling denominators.
- **DO NOT** group by `cancer_study.type_of_cancer_id` for `msk_chord_2024`, `msk_impact_50k_2026`, or GENIE — they're `type_of_cancer_id = 'mixed'`. Use `clinical_data_derived.CANCER_TYPE`.
- **DO NOT** try to debug a >100% result query-by-query. See the STOP rule above.
- **DO NOT** combine per-study frequencies by hand (`SUM(altered) / SUM(profiled)`, or an average of percentages) — call `cross_study_alteration_frequency`; it pools with a random-effects model and refuses overlapping studies.

## Overview
For accurate gene mutation frequency calculations, you must use gene-specific profiling denominators, not study-wide sample counts.

## Key Tables & Relationships

**genomic_event_derived** (altered samples, one row per event) and **sample_to_gene_panel_derived** (profiled samples per panel) joined through `sample_unique_id`; **gene_panel_to_gene_derived** lists each panel's genes.

### CRITICAL: Use Derived Tables
**Don't join raw tables manually.** Use these pre-computed views:

**genomic_event_derived**: Pre-joined mutation + sample + gene data
- Contains: sample_unique_id, hugo_gene_symbol, mutation_type, mutation_status, variant_type
- Filter: `variant_type = 'mutation'` for mutations
- Filter by study: `cancer_study_identifier = 'your_study_id'`

**sample_to_gene_panel_derived**: Gene-specific profiling coverage data
- Use for calculating gene-specific profiled sample denominators
- Critical for accurate frequency calculations per gene

## Critical Principles

### CRITICAL: Mutation Frequency Calculation Workflow
**For identifying most frequently mutated genes:**

1. **Step 1**: Use `genomic_event_derived` table ONLY for getting altered counts per gene
2. **Step 2**: Use `sample_to_gene_panel_derived` tables for gene-specific profiling denominators
3. **Step 3**: Calculate gene-specific frequencies using gene-specific denominators
4. **Step 4**: For EACH gene in results, run separate profiling queries

### Key Rules:
- **DO NOT use genomic_event_derived for total sample counts** - this gives study-wide counts, not gene-specific
- Report **the counting unit the question asks for** (see Counting Unit above) and name it
- **Each gene has different profiling coverage** - denominators vary by gene
- Sample frequency: numberOfAlteredSamplesOnPanel / gene_specific_profiled_samples
- Patient frequency: altered patients with at least one profiled altered sample / patients with at least one sample profiled for the gene
- **CRITICAL: Each gene will have different profiling coverage** (e.g., TP53 might be profiled in 25,040 samples, MUC16 in 23,000)

## Recommended Query Pattern

### Step 1: Get Altered Sample Counts per Gene
```sql
SELECT
    hugo_gene_symbol AS hugoGeneSymbol,
    entrez_gene_id AS entrezGeneId,
    COUNT(DISTINCT sample_unique_id) AS numberOfAlteredSamples,
    COUNT(DISTINCT CASE WHEN off_panel = 0 THEN sample_unique_id END) AS numberOfAlteredSamplesOnPanel,
    COUNT(*) AS totalMutationEvents
FROM genomic_event_derived
WHERE
    variant_type = 'mutation'
    AND mutation_status != 'UNCALLED'
    -- [Additional filters for specific studies/genes as needed]
GROUP BY entrez_gene_id, hugo_gene_symbol
ORDER BY numberOfAlteredSamplesOnPanel DESC;
```

## CRITICAL: Gene-Specific Profiling Denominators

### Step 2: Calculate Gene-Specific Profiled Samples (REQUIRED FOR EACH GENE)
**WORKFLOW REQUIREMENT:** For EACH gene in your results, run separate profiling queries:

```sql
-- REQUIRED: Gene-specific profiled samples (DO THIS FOR EACH GENE)
SELECT COUNT(DISTINCT stgp.sample_unique_id) AS numberOfProfiledSamples
FROM sample_to_gene_panel_derived stgp
JOIN gene_panel_to_gene_derived gpg ON stgp.gene_panel_id = gpg.gene_panel_id
WHERE stgp.alteration_type = 'MUTATION_EXTENDED'
  AND gpg.gene = 'TP53'  -- Replace with actual gene symbol for each gene
  AND stgp.cancer_study_identifier = 'ACTUAL_STUDY_ID';  -- Replace with correct study identifier
```

### WES (Whole Exome Sequencing) Studies
For studies using WES (gene_panel_id = 'WES'), ALL genes are profiled in ALL samples. You can use a simpler approach:

```sql
-- For WES studies: total profiled = total samples with mutation profiling
SELECT COUNT(DISTINCT sample_unique_id) AS numberOfProfiledSamples
FROM sample_to_gene_panel_derived
WHERE alteration_type = 'MUTATION_EXTENDED'
  AND cancer_study_identifier = 'ACTUAL_STUDY_ID';
```

### Step 3: Calculate Frequencies
**Table Format Requirements:**
| Gene | # Mutations | # Samples | Profiled Samples | Sample % |

**Column Meanings:**
- **# Mutations** = totalMutationEvents (total mutation events)
- **# Samples** = numberOfAlteredSamplesOnPanel (altered samples, off_panel = 0)
- **Profiled Samples** = gene-specific profiled samples from Step 2
- **Sample %** = (# Samples / Profiled Samples) × 100

## Driver / Oncogenic Mutations Only

"Oncogenic", "driver" or "pathogenic" narrows the question to annotated drivers. The database can only partly answer it:

- `genomic_event_derived.driver_filter` holds the study's own custom driver annotation: `'Putative_Driver'`, `'Putative_Passenger'`, or `''` (not annotated). `driver_filter_annotation` has the free-text reason (e.g. "Pathogenic or Likely-Pathogenic"). Only a few studies supply it — mainly clonal hematopoiesis studies (`msk_ch_*`); TCGA, MSK-IMPACT and MSK-CHORD do not.
- OncoKB oncogenicity is computed by the cBioPortal web app at view time and is **not stored** in the database.

Check the study first:

```sql
SELECT driver_filter, count() AS mutations
FROM genomic_event_derived
WHERE cancer_study_identifier = 'your_study_id' AND variant_type = 'mutation'
GROUP BY driver_filter;
```

- **Annotations present:** add `AND driver_filter = 'Putative_Driver'` to the numerator and say the counts use the study's own driver annotation.
- **Only `''`:** say the database has no driver annotation for this study, report the all-mutation numbers labelled as such (never as "oncogenic"), and give an OncoPrint / results-view link with the OQL `DRIVER` modifier (e.g. `KRAS: DRIVER`), where cBioPortal applies OncoKB and hotspot annotations.

## Mutant vs Wild-Type Groups

**Wild-type = profiled for the gene AND no mutation of any kind in it.** Never "patients with some mutation row in the gene" (that makes WT tiny), never unprofiled samples, never "not this variant" (R132G/R132C carriers are neither R132H nor WT).

Profiled patients — `sample_to_gene_panel_derived` has no patient column, so map through `clinical_data_derived`:

```sql
SELECT uniqExact(c.patient_unique_id) AS profiled_patients
FROM sample_to_gene_panel_derived s
JOIN (SELECT DISTINCT sample_unique_id, patient_unique_id FROM clinical_data_derived
      WHERE cancer_study_identifier = 'gbm_tcga_pan_can_atlas_2018') c USING sample_unique_id
WHERE s.cancer_study_identifier = 'gbm_tcga_pan_can_atlas_2018' AND s.alteration_type = 'MUTATION_EXTENDED';
-- 390 profiled; IDH1 R132H 22, R132G 1, R132C 1 → R132H 22 vs WT 366
```

This is correct for WES studies. For targeted-panel studies, restrict to samples whose panel covers the gene (the `gene_panel` join in Step 2, or `mutation_panel_gene_coverage`).

**"What else is altered in X-mutant tumors?"** Frequencies inside the mutant group alone are dominated by large passenger genes (TTN, MUC16) that are just as common in WT. Use `co_altered_genes_in_study`, which reports each gene's % in X-mutant AND X-WT and ranks by the difference:

```sql
SELECT * FROM co_altered_genes_in_study(study = 'luad_tcga_pan_can_atlas_2018', gene = 'KRAS', top_n = 20);
-- 168 KRAS-mutant / 398 WT: TP53 36.9 vs 58.5, EGFR 0.6 vs 17.3, STK11 22.6 vs 9.3,
-- KEAP1 20.8 vs 16.8 (not in top 20), TTN 48.8 vs 47.7 (not in top 20)
```

Columns: `hugo_gene_symbol`, `mutant_altered` / `mutant_profiled` / `mutant_pct`, `wildtype_altered` / `wildtype_profiled` / `wildtype_pct`, `pct_difference` (mutant − WT, percentage points). Both groups are samples profiled for `gene`; each other gene's denominator counts only group samples profiled for it (panel-aware). Genes mutated in fewer than 10 samples in total are dropped. Mutation-only (no CNA/SV). In multi-cancer studies (msk_chord_2024) differences also reflect cancer-type composition (KRAS-mutant vs APC: colorectal enrichment) — say so, or use a single-cancer study.

Whether a difference is significant needs Fisher's exact — hand off to cBioPortal's Comparison / Mutual Exclusivity tab (see `statistical-tests-guide`).

## Combined Mutation + CNA Rate (Pathway / OncoPrint-Style)

For "% of tumors with an alteration in genes A, B, C" (mutation OR amplification/deep deletion), use the **`<study>_cnaseq` sample list** (table `sample_list_members`, column `list_stable_id`) as the denominator — samples profiled for both mutation and CNA, which is cBioPortal's default case set for mutation+CNA queries. Count only AMP (`2`) and HOMDEL (`-2`), not gains/shallow losses.

```sql
WITH cs AS (
    SELECT sample_unique_id AS sid
    FROM sample_list_members
    WHERE list_stable_id = 'gbm_tcga_pan_can_atlas_2018_cnaseq'
)
SELECT (SELECT count() FROM cs) AS n,
       uniqExact(sample_unique_id) AS altered,
       round(altered * 100 / n, 1) AS pct
FROM genomic_event_derived
WHERE cancer_study_identifier = 'gbm_tcga_pan_can_atlas_2018'
  AND hugo_gene_symbol IN ('CDKN2A', 'CDK4', 'RB1')
  AND ((variant_type = 'mutation' AND mutation_status != 'UNCALLED')
       OR (variant_type = 'cna' AND cna_alteration IN (2, -2)))
  AND sample_unique_id IN (SELECT sid FROM cs);
-- 304 / 378 = 80.4% (CDKN2A 217, CDK4 60, RB1 47). The `_all` list (592) as denominator would give 435/592 = 73.5%.
```

A navigator link for this should use `case_set_id=<study>_cnaseq`. An "any-profiled" denominator is also defensible — state which one you used.

## Top Co-Occurring Gene Pairs (Raw Counts)

Dedupe to one row per (sample, gene) **before** the self-join; self-joining mutation rows counts a sample once per mutation pair and inflates the counts.

```sql
WITH cohort AS (SELECT DISTINCT sample_unique_id FROM clinical_data_derived
                WHERE cancer_study_identifier = 'msk_chord_2024' AND attribute_name = 'CANCER_TYPE'
                  AND attribute_value = 'Breast Cancer'),
sg AS (SELECT DISTINCT sample_unique_id, hugo_gene_symbol FROM genomic_event_derived
       WHERE cancer_study_identifier = 'msk_chord_2024' AND variant_type = 'mutation'
         AND mutation_status != 'UNCALLED' AND off_panel = 0
         AND sample_unique_id IN (SELECT sample_unique_id FROM cohort))
SELECT a.hugo_gene_symbol AS g1, b.hugo_gene_symbol AS g2, count() AS both_mutated
FROM sg a JOIN sg b ON a.sample_unique_id = b.sample_unique_id AND a.hugo_gene_symbol < b.hugo_gene_symbol
GROUP BY g1, g2 ORDER BY both_mutated DESC LIMIT 10;
-- 5,368 samples: PIK3CA+TP53 597, CDH1+PIK3CA 346, MAP3K1+PIK3CA 256, GATA3+PIK3CA 230, KMT2C+PIK3CA 218
```

These are raw counts; common genes pair often by chance. Co-occurrence/exclusivity significance → cBioPortal's Mutual Exclusivity tab (see `statistical-tests-guide`).

## WORKFLOW REQUIREMENTS

### Critical Requirements for Accurate Analysis:
1. **Exclude UNCALLED mutations**: `mutation_status != 'UNCALLED'`
2. **Use numberOfAlteredSamplesOnPanel**: Filter `off_panel = 0` for accurate sample frequency calculations
3. **For EACH gene in results**: Run separate profiling queries using `sample_to_gene_panel_derived`
4. **DO NOT use study-wide counts**: from genomic_event_derived for denominators
5. **Include denominator columns**: showing gene-specific profiled samples per row
6. **Replace gene symbols**: Replace 'TP53' in profiling queries with actual gene symbol for each gene

### Expected Results Format:
- **Example for MSK-CHORD TP53 (illustrative only)**: sample % = (# Samples / Profiled Samples) × 100. For example, if a gene has 13,105 altered samples out of 25,040 profiled, the sample frequency is (13,105 / 25,040) × 100 ≈ 52.4%. Actual counts will depend on the specific dataset version and filters used.
- **Each gene varies**: TP53, MUC16, TTN, etc. will have different profiling coverage

## Complete Analysis Example

### Method 1: Automated Query
Use the `top_mutated_genes_in_study` view. It adds WES samples (`gene_panel_id = 'WES'`, profiled for every gene) to the per-gene panel coverage; a denominator built only from named-panel gene lists drops them.

```sql
SELECT hugo_gene_symbol, total_mutation_events AS mutations, altered_samples, profiled_samples, frequency_pct
FROM top_mutated_genes_in_study(study = 'your_study_id', top_n = 20);
-- os_target_gdc (WES): TP53 32/143 = 22.4%, MUC16 16/143, TTN 16/143
```

### Method 2: Manual Per-Gene Queries (when no view fits)
**Step 1**: Get top mutated genes
**Step 2**: For each gene, run individual profiling query
**Step 3**: Combine results manually with proper denominators

## Important Notes

- **Off-panel filtering**: Use `off_panel = 0` to exclude mutations not covered by the gene panel
- **Mutation status filtering**: Exclude `UNCALLED` mutations for accurate counts
- **Study-specific analysis**: Always filter by specific cancer study for consistent results
- **Counting unit**: patient and sample counts differ when patients have several samples; use the one the question asks about
- **Be efficient**: Minimize database calls where possible

## Copy Number Alteration (CNA) Queries

CNA data uses **numeric values**, not strings:
- `cna_alteration = 2` → Amplification (AMP)
- `cna_alteration = -2` → Homozygous Deletion (HOMDEL)

```sql
-- Get amplified genes
SELECT hugo_gene_symbol, COUNT(DISTINCT sample_unique_id) as amp_count
FROM genomic_event_derived
WHERE variant_type = 'cna'
  AND cna_alteration = 2  -- AMP (not 'AMP')
  AND cancer_study_identifier = 'your_study'
GROUP BY hugo_gene_symbol
ORDER BY amp_count DESC;
```

For ranked AMP/HOMDEL genes in a study use `top_cna_genes_in_study`; for one gene's full distribution use `gene_cna_distribution_in_study` (see [Single-study views](#single-study-views-matching-the-portals-study-view-charts)).

**`genomic_event_derived` stores only AMP (2) and HOMDEL (-2).** Shallow deletion / HETLOSS (-1), diploid (0) and gain (1) are only in `genetic_alteration_derived` with `profile_type = 'gistic'`, where `alteration_value` is a String. Never conclude "no shallow deletions" from `cna_alteration = -1` returning 0 rows.

```sql
-- Full GISTIC distribution for one gene (all values -2..2)
SELECT alteration_value, count() AS samples
FROM genetic_alteration_derived
WHERE cancer_study_identifier = 'gbm_tcga_pan_can_atlas_2018' AND hugo_gene_symbol = 'CDKN2A'
  AND profile_type = 'gistic' AND alteration_value NOT IN ('', 'NA')
GROUP BY alteration_value;
-- -2: 322, -1: 114, 0: 119, 1: 20  (575 profiled)
```

## Key Column Names in genomic_event_derived

| Column | Description |
|--------|-------------|
| `hugo_gene_symbol` | Gene symbol (e.g., TP53, KRAS) |
| `mutation_variant` | Protein change (e.g., R175H, G12D) - NOT `protein_change` |
| `mutation_type` | Mutation type (Missense_Mutation, Nonsense_Mutation, etc.) |
| `mutation_status` | SOMATIC, UNKNOWN, UNCALLED |
| `variant_type` | mutation, cna, structural_variant |
| `cna_alteration` | 2 (AMP) or -2 (HOMDEL) only; -1/0/1 are in `genetic_alteration_derived` (`profile_type = 'gistic'`) |
| `off_panel` | 0 (on-panel) or 1 (off-panel) |

## Common Mistakes to Avoid

### ❌ DON'T: Filter mutation_status = 'SOMATIC'
Include ALL statuses ('SOMATIC', 'UNKNOWN', etc.) - use `!= 'UNCALLED'` instead

### ❌ DON'T: Use study-wide totals for gene frequencies
```sql
-- WRONG: This gives incorrect frequencies
SELECT hugo_gene_symbol,
       COUNT(*) as mutations,
       (SELECT COUNT(DISTINCT sample_unique_id) FROM genomic_event_derived
        WHERE cancer_study_identifier = 'study') as total_samples
```

### ✅ DO: Use gene-specific profiling denominators
Each gene has different profiling coverage - always use gene-specific denominators from `sample_to_gene_panel_derived`.

## Schema Relationships

**Key Relationships:**
- cancer_study.cancer_study_identifier → identifies the study
- `*_derived` tables carry `cancer_study_identifier` and the globally unique `sample_unique_id` / `patient_unique_id`; join them on those, not on internal ids

**Always filter by study**: JOIN with cancer_study WHERE cancer_study_identifier = 'your_study_id'
