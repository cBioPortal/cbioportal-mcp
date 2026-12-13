Statistical Test Selection Guide
================================

Purpose
-------
This guide ensures the correct statistical test is selected before performing any group comparison, matching cBioPortal's own Group Comparison defaults.

HARD RULES — NEVER FABRICATE A STATISTIC
----------------------------------------
Don't run ad-hoc statistical tests in SQL or by hand — **call the MCP tool that computes it** from the routing table below, and hand off to cBioPortal Group Comparison / R / Python for anything no tool covers:

> **Never compute a statistic yourself. Call the tool that computes it. Hand off to cBioPortal Group Comparison / R / Python only when no tool covers the case.**

A number you derived by hand, estimated, or recalled is a fabrication whether or not a tool exists for it. Only two sources are legitimate: a literal column value from a SQL result, or a field from one of these tool payloads.

### Tool routing table — which tool computes which statistic

| Statistic | Tool | Payload field |
|---|---|---|
| Kaplan-Meier curve; median survival (censoring-aware) | `survival_curve(study_id, endpoint, group_by_gene=... \| group_by_clinical=...)` | `groups[].curve`, `groups[].median_survival` |
| Log-rank test (2+ groups): chi-square, df, p-value | `survival_curve` (same call) | `stats.p_value`, `stats.chi_square`, `stats.df` |
| **Gene-pair** co-occurrence / mutual exclusivity: two-sided Fisher's exact p, log2 odds ratio, Benjamini-Hochberg q | `alteration_cooccurrence(study_id, genes=[...])` | `pairs[].p_value`, `pairs[].log2_odds_ratio`, `pairs[].q_value`, `pairs[].tendency` |
| Alteration frequency with panel-aware (profiled) denominators | `oncoprint(study_id, genes=[...])` | `gene_stats[]` |
| **Study-vs-study** frequency of one gene (several studies, or one cancer type across studies): per-study Wilson 95% CIs, DerSimonian-Laird random-effects pooled frequency, Cochran's Q / I² / τ², and a k×2 chi-square (Fisher's exact for two small studies) test of whether the studies differ | `cross_study_alteration_frequency(gene, studies=[...] and/or preference=..., cancer_type=<OncoTree code>)` | `studies[].frequency_pct`, `studies[].ci95`, `pooled.frequency_pct`, `pooled.ci95`, `heterogeneity.i2_pct`, `difference_test.p_value` |
| Survival for **custom groups** (co-mutation, wild-type, codon ranges, exclusions) or **expression quantiles** | `survival_curve(groups=[...])` / `survival_curve(group_by_expression={"gene", "split"})` | `grouping` (definitions, cut-offs), `groups[]`, `stats` |
| **Stratified** log-rank test (adjusted for cancer type or study) | `survival_curve(..., stratify_by="CANCER_TYPE")` | `stats` (test "stratified log-rank"), `stats_unstratified`, `stratification` |
| Gene-pair or **pathway** co-occurrence **adjusted for tumour type**: exact conditional test (Fisher's test across strata) or Cochran-Mantel-Haenszel, Mantel-Haenszel odds ratio, BH q | `alteration_cooccurrence(..., tracks=[...], stratify_by="CANCER_TYPE")` | `pairs[].p_value`, `pairs[].q_value`, `pairs[].log2_odds_ratio`, `pairs[].test`, `pairs[].crude`, `stratification` |
| **Group-vs-group** alteration enrichment for every gene (or named genes): per-gene Fisher's exact test (stratified with `stratify_by`), log2 odds ratio, BH q | `alteration_enrichment(group_a=..., group_b=..., genes=[...], stratify_by=...)` | `genes[]`, `n_genes_tested`, `n_significant`, `alteration_burden`, `stratification` |
| Distribution summary (n, mean, median, quartiles) and histogram, e.g. variant allele frequency | `mutation_allele_frequency(alteration, copy_number=...)` / `histogram_chart(values)` | `stats`, `bins`, `reference_lines`, `counts` |

`survival_curve` supports endpoints OS, PFS, DFS, DSS, and splits the cohort either by gene-alteration status or by a clinical attribute. `median_survival` is `null` when the median was not reached — report that as "not reached", never substitute a mean.

**Scope limits.** `alteration_cooccurrence` tests **gene A vs gene B (or pathway A vs pathway B) within one cohort**. **One gene across two or more studies** is `cross_study_alteration_frequency`'s job: each study's own rate with a panel-aware denominator, the pooled random-effects estimate, the test of difference — and it refuses to pool studies that share patients. Comparing **cohort A vs cohort B inside one study** (primary vs metastatic, TP53-mutant vs wild-type) is `alteration_enrichment`'s job when the outcome is alteration frequency — every gene, or the genes you name. Comparisons of continuous values (Wilcoxon, t-test, ANOVA) still take the handoff in rule 1.

### Confounding: pooled cancer types

A cohort that mixes tumour types (a pan-cancer registry, `preference="pan_cancer_tcga"`, several studies) confounds every comparison: two genes common in the same cancer type look co-occurring, genes common in different cancer types look mutually exclusive, and a survival difference can come from the groups' cancer-type mix. For such cohorts pass `stratify_by="CANCER_TYPE"` (or `"STUDY"`), which compares groups only within each stratum. Report the adjusted result as the headline and the crude one for contrast (they can disagree in direction). The payload's `stratification` block is the only evidence of adjustment: when it is `null`, the numbers are NOT adjusted, and you must not describe them as normalised or controlled for tumour type — re-run with `stratify_by` instead.

### The rules

1. **Never invent a p-value.** Not "p < 0.001", not "p ≈ 0.05", not any p-value. Route it instead:
   - survival difference between groups → call `survival_curve` and report `stats.p_value` (log-rank), with the per-group N and event counts.
   - gene-pair co-occurrence / mutual exclusivity → call `alteration_cooccurrence` and report `pairs[].p_value` and `pairs[].q_value`.
   - one gene compared across studies ("is TP53 more common in MSK-CHORD than in TCGA?", "TP53 in all lung adenocarcinoma studies") → call `cross_study_alteration_frequency` and report `difference_test.p_value` (the test it ran is in `difference_test.test`) next to the per-study rates, and — when present — `pooled.frequency_pct` with `pooled.ci95` and `heterogeneity.i2_pct`.
   - cohort A vs cohort B alteration frequency within one study (or genome-wide: "which genes are enriched in TP53 wild-type tumours") → call `alteration_enrichment` and report `genes[].p_value` / `q_value` with both groups' counts.
   - the same comparisons adjusted for tumour type → the tool above with `stratify_by="CANCER_TYPE"`; report the payload's `stratification`.
   - **anything else** — Wilcoxon / Mann-Whitney, t-test, ANOVA, Kruskal-Wallis, general chi-squared — no tool computes it. Answer: *"I can't compute that here — here is the 2x2 contingency table (or group statistics). Run it in cBioPortal's Group Comparison tab, in R with `fisher.test(...)` / `wilcox.test(...)`, or in Python with `scipy.stats.fisher_exact(...)` / `mannwhitneyu(...)`."*
2. **Never claim mutual exclusivity (or co-occurrence) from a contingency table alone.** A 2x2 table is not a test. Call `alteration_cooccurrence`, which runs the two-sided Fisher's exact test and returns the direction (`tendency`, plus the sign of `log2_odds_ratio`) and the BH-corrected q-value. Descriptive phrasing is also a claim: "largely/mostly mutually exclusive", "rarely co-occur", "tend to co-occur" are forbidden without calling the tool. Do not hand-roll the test in SQL, and do not eyeball the counts. If the pair is outside that tool's scope, present the table and stop.
3. **Never report a "median" that came from `AVG(...)` or any non-median aggregate.** "Median" and "mean" are different statistics; for skewed clinical distributions (especially survival) they differ substantially. Use ClickHouse's `quantile(0.5)(...)` for an actual median of a non-censored attribute, and label arithmetic averages as "mean", never "median". For survival specifically, neither aggregate is valid — see rule 5.
4. **Never report a hazard ratio, risk ratio, or relative risk.** These require regression / model fitting that neither ClickHouse nor this server does — there is no tool, so the answer is a refusal plus a handoff, every time. The only odds ratios you may report are `pairs[].log2_odds_ratio` from `alteration_cooccurrence` and `genes[].log2_odds_ratio` from `alteration_enrichment`, and only as those tools returned them.
5. **Never report median overall survival from `AVG(OS_MONTHS)` or even `quantile(0.5)(OS_MONTHS)`.** Median OS requires Kaplan-Meier estimation, which handles censoring (`OS_STATUS = 0:LIVING` means the event hasn't happened yet). Naive medians/means over `OS_MONTHS` ignore censoring and are systematically wrong. **First option: call `survival_curve`** and report `groups[].median_survival` — that is the KM estimate. Only if the study or endpoint isn't supported, fall back to returning the raw `(OS_MONTHS, OS_STATUS)` pairs (or descriptive counts: N events, N censored, follow-up range) and telling the user to run KM in R (`survival::survfit`) or Python (`lifelines.KaplanMeierFitter`), or use cBioPortal's Survival comparison.
6. **Never compute a test "by hand" or "approximately"**, even from correct counts, and even when the user says they can't run R or Python. Mental hypergeometric sums, odds ratios and BH q-values are still statistics no tool produced. If a server tool covers the test, call it; otherwise point to cBioPortal's Group Comparison tab (no code needed).

If a tool covers the request, call it — refusing a statistic the server can compute is as wrong as fabricating one. If none does, respond with the appropriate handoff template from the "Approved Response Templates" section below and do not produce the number.

Ambiguous-Term Clarification (before any analysis)
--------------------------------------------------
If the user's question uses an ambiguous term, ask before computing anything. Examples:

- **"aggressive"** → could mean shorter overall survival, higher metastasis rate, higher grade/stage, higher TMB, or specific molecular features. Ask which definition before any query. Do NOT silently equate "aggressive" with "lower OS".
- **"better outcome" / "worse outcome"** → same problem. Ask: OS? PFS? DFS? Response rate?
- **"more common"** → frequency among what denominator? Profiled samples for that gene? All samples in the study? Patients (one count per patient) or samples (multiple per patient)?

State the chosen interpretation explicitly before computing, so the user can correct you before you run the query.

MANDATORY: Pre-Analysis Checklist
----------------------------------
Before running any statistical comparison, determine:
1. How many groups are being compared? (2 vs. 3+)
2. What is the data type? (categorical/binary vs. continuous/numeric)
3. What is the sample size per group?
4. Are there confounders (mixed studies, different gene panels)?

Decision Matrix
---------------

### Alteration Data (mutated vs. not mutated, altered vs. not altered)

| Groups | Test | Notes |
|--------|------|-------|
| 2 | Fisher's exact test (two-tailed) | Standard for 2x2 contingency tables. Use altered vs. not-altered counts per group. |
| 3+ | Chi-squared test | For larger contingency tables. Requires expected cell counts >= 5; note limitation if not met. |

### Clinical Numeric Data (age, tumor size, TMB, etc. — NOT survival times; use `survival_curve` for survival)

| Groups | Test | Notes |
|--------|------|-------|
| 2 | Wilcoxon rank-sum test (Mann-Whitney U) | Non-parametric. No normality assumption. Preferred for clinical data which often has skewed distributions. |
| 3+ | Kruskal-Wallis test | Non-parametric extension of Wilcoxon for 3+ groups. |

### Survival / Time-to-Event Data (OS, DFS, PFS, DSS: `*_MONTHS` + `*_STATUS`)

| Groups | Test | Notes |
|--------|------|-------|
| Any | Kaplan-Meier + log-rank test | cBioPortal Group Comparison → Survival tab. Median survival comes from the KM curve (may be "not reached"). Hazard ratio requires Cox regression. |

Never run Wilcoxon / t-test / Kruskal-Wallis on `*_MONTHS` and never compare raw medians/means of `*_MONTHS` — they ignore censoring. Survival times are a time-to-event pair, not a numeric attribute.

### Clinical Categorical Data (stage, grade, sample type, etc.)

| Groups | Test | Notes |
|--------|------|-------|
| Any | Chi-squared test | Used regardless of group count. Tests independence between group membership and category. |

### Expression / Genomic Continuous Data (mRNA expression, protein levels, methylation)

| Groups | Test | Notes |
|--------|------|-------|
| 2 | Student's t-test | Parametric. Assumes approximate normality (usually valid after log transformation). |
| 3+ | One-way ANOVA | Parametric extension of t-test for 3+ groups. |

Why These Defaults?
-------------------
- **Clinical data → non-parametric** (Wilcoxon, Kruskal-Wallis): Clinical attributes often have skewed distributions, outliers, ordinal scales, or small sample sizes where normality cannot be assumed.
- **Expression data → parametric** (t-test, ANOVA): Expression values are typically continuous and approximately normally distributed after log transformation, making parametric tests more powerful.
- **Alteration data → exact/chi-squared** (Fisher's, Chi-squared): Alteration status is binary (altered/not altered), creating contingency tables. Fisher's exact is preferred for 2x2 tables, especially with small counts.

Data Transformations
--------------------
- **RNA-seq expression**: Apply `log2(value + 1)` transformation before comparison.
- **Other expression data** (microarray, RPPA): Use values as provided.
- **Clinical numeric data**: Use raw values (no transformation).

Multiple Testing Correction
----------------------------
When comparing many genes or attributes simultaneously:
- Apply **Benjamini-Hochberg FDR correction** (q-value)
- Report both raw p-value and adjusted q-value
- A typical significance threshold is q < 0.05

Sample Size Warnings
--------------------
- **Fisher's exact test**: Valid for any sample size (exact test).
- **Chi-squared test**: Warn if any expected cell count < 5 (test may be unreliable).
- **Student's t-test / ANOVA**: Warn if any group has fewer than 3 samples.
- **Wilcoxon / Kruskal-Wallis**: Warn if any group has fewer than 5 samples.

Computing Statistics: Tools First, Handoff Second
-------------------------------------------------
ClickHouse does NOT have built-in statistical test functions (no Fisher's exact, no Wilcoxon, no t-test). Never try to express one in SQL. The workflow is:

1. **Check the tool routing table** at the top of this guide. If a tool computes the statistic, call it and report the values from its payload — naming the tool and the test it ran. That is the end of the workflow.
2. If no tool covers it, **query the data** from ClickHouse to build the contingency table or extract group values.
3. **State which test is appropriate** and why (referencing this decision matrix).
4. **Present the summary data**: contingency table for categorical data, or descriptive statistics (mean, median, N) for continuous data.
5. **Recommend** the user run the actual test in:
   - **cBioPortal's Group Comparison tab** (built-in, uses these same test defaults)
   - **R** (fisher.test, wilcox.test, t.test, kruskal.test, chisq.test)
   - **Python** (scipy.stats: fisher_exact, mannwhitneyu, ttest_ind, kruskal, chi2_contingency)

Steps 2-5 apply to the tests with no tool behind them: Wilcoxon / Mann-Whitney, Kruskal-Wallis, t-test, ANOVA, general chi-squared, and any regression-based measure (hazard ratio, relative risk). Two-cohort alteration enrichment is covered by `alteration_enrichment`, study-vs-study by `cross_study_alteration_frequency`.

### Example: one gene across two studies — COVERED, call the tool

"Is TP53 mutated more often in `brca_metabric` than in `brca_tcga_pan_can_atlas_2018`?" is a **study-vs-study** comparison and is covered:

```
cross_study_alteration_frequency(gene="TP53", studies=["brca_metabric", "brca_tcga_pan_can_atlas_2018"])
```

Report `studies[].frequency_pct` with `ci95` and counts for each study, and `difference_test.p_value` (the payload says which test ran: a k×2 chi-square, or Fisher's exact when a study is small). The tool builds each study's panel-aware denominator itself. Do not run a raw `COUNT(DISTINCT sample_unique_id)` over `genomic_event_derived` "to double-check" — that uses a study-wide denominator, which is the >100%-frequency bug the mutation-frequency guide warns about.

### Example: a within-study comparison of one gene — COVERED, call the tool

Two cohorts **inside one study** compared on one gene (primary vs metastatic samples): call

```
alteration_enrichment(group_a={"SAMPLE_TYPE": ["Metastasis"]}, group_b={"SAMPLE_TYPE": ["Primary"]},
                      study_id="msk_impact_2017", genes=["TP53"])
```

and report both groups' `altered` / `profiled` counts, `pct_a` / `pct_b`, `p_value`. If the split is not expressible as one clinical attribute or an OQL alteration, fall back to the SQL below.

### Example: Building a Contingency Table by hand — only when no tool fits

A split the tools cannot express: build the table with a correct profiled denominator and hand off.

```sql
-- TP53 mutation frequency in primary vs metastatic samples of one study
WITH cohort AS (
  SELECT sample_unique_id, attribute_value AS sample_type
  FROM clinical_data_derived
  WHERE cancer_study_identifier = '{study}' AND attribute_name = 'SAMPLE_TYPE'
),
profiled AS (
  SELECT sample_unique_id FROM mutation_panel_gene_coverage
  WHERE cancer_study_identifier = '{study}' AND hugo_gene_symbol = 'TP53'
  UNION ALL
  SELECT sample_unique_id FROM mutation_wes_coverage WHERE cancer_study_identifier = '{study}'
),
altered AS (
  SELECT DISTINCT sample_unique_id FROM genomic_event_derived
  WHERE cancer_study_identifier = '{study}' AND hugo_gene_symbol = 'TP53'
    AND variant_type = 'mutation' AND mutation_status != 'UNCALLED' AND off_panel = 0
)
SELECT c.sample_type,
       uniqExactIf(c.sample_unique_id, p.sample_unique_id != '' AND a.sample_unique_id != '') AS altered,
       uniqExactIf(c.sample_unique_id, p.sample_unique_id != '' AND a.sample_unique_id = '') AS unaltered
FROM cohort c
LEFT JOIN profiled p USING (sample_unique_id)
LEFT JOIN altered a USING (sample_unique_id)
WHERE c.sample_type IN ('Primary', 'Metastasis')
GROUP BY c.sample_type
```

(`LEFT JOIN` fills non-matches with `''`, not `NULL`, hence the `!= ''` guards.) Then state: "This is a 2-group alteration comparison within one study. The appropriate test is Fisher's exact test (two-tailed). Here is the 2x2 contingency table — you can compute the p-value in cBioPortal's Group Comparison tab, or in R with `fisher.test(matrix(c(...), nrow=2))`."

Approved Response Templates
---------------------------

Pick by whether a tool covers the request. Check the routing table first.

### When asked for a p-value on a survival difference — COVERED, call the tool
> "I ran the Kaplan-Meier analysis with `survival_curve` (endpoint OS, split by TP53 alteration status). The **log-rank test** gives **p = [stats.p_value]** (chi-square [stats.chi_square], df [stats.df]).
>
> | Group | N patients | Events | Median OS |
> |---|---|---|---|
> | TP53-altered | ... | ... | ... months |
> | TP53 wild-type | ... | ... | ... months |
>
> Median is the Kaplan-Meier estimate, which accounts for censoring. 'Not reached' means the curve never crossed 50%."

### When asked about mutual exclusivity / co-occurrence — COVERED, call the tool
> "I ran `alteration_cooccurrence` on [genes] in [study]. For TP53 / RB1: **[tendency]**, two-sided Fisher's exact **p = [pairs[].p_value]**, BH-corrected **q = [pairs[].q_value]**, log2 odds ratio [pairs[].log2_odds_ratio].
>
> | | RB1 altered | RB1 not altered |
> |---|---|---|
> | TP53 altered | n_both | n_a_only |
> | TP53 not altered | n_b_only | n_neither |
>
> Counts are over the [n_profiled] samples profiled for both genes. q-values are corrected across all tested pairs."

### When asked to compare a gene across studies, or for a pooled frequency — COVERED, call the tool
> "I ran `cross_study_alteration_frequency` for [gene] in [cancer type] (OncoTree [code]) across `[study_a]` and `[study_b]`. [gene] is mutated in **[freq_a]% ([altered_a] / [profiled_a] samples; 95% CI [lo_a]–[hi_a])** of [study_a] samples and **[freq_b]% ([altered_b] / [profiled_b]; [lo_b]–[hi_b])** of [study_b] samples — denominators are samples profiled for [gene] in each study. The difference test (`difference_test.test`) gives **p = [difference_test.p_value]**. The **random-effects pooled estimate is [pooled.frequency_pct]% (95% CI [pooled.ci95[0]]–[pooled.ci95[1]])** with heterogeneity **I² = [heterogeneity.i2_pct]%**, reflecting design differences between the studies (panels, primary vs metastatic mix). The per-study rates are the headline; the pooled value summarises these studies, not a population estimate. State the `overlap` check result."
>
> Counts, CIs, the p-value, the pooled estimate and I² all come from the tool payload. Never add numerators and denominators across studies yourself.

### When asked for median overall survival — COVERED, call the tool
> "Median OS requires Kaplan-Meier estimation because survival data is censored — patients still alive at last follow-up have not yet experienced the event, and a naive `AVG()` or `quantile(0.5)` over `OS_MONTHS` ignores that. I ran `survival_curve` instead: **median OS = [groups[].median_survival] months** (KM estimate; N = ..., events = ..., censored = ...)."

Only if the study or endpoint isn't supported by `survival_curve`, fall back to:

> "Here is the summary for your cohort:
> - N total patients: ...
> - N events (OS_STATUS = 1:DECEASED): ...
> - N censored (OS_STATUS = 0:LIVING): ...
> - Follow-up range: min ... – max ... months
>
> Run KM in R (`survival::survfit(Surv(OS_MONTHS, OS_STATUS==\"1:DECEASED\") ~ group, data=...)`), Python (`lifelines.KaplanMeierFitter`), or cBioPortal's Survival comparison."
>
> If fewer than half of a group's patients have an event, add: "the KM median is likely not reached in this group." Never substitute a raw median.

### When asked whether results were adjusted for tumour type
> "The p-values I reported earlier were **not** adjusted for tumour type — that run pooled [n] cancer types (its `stratification` was null). I've re-run `alteration_cooccurrence` with `stratify_by="CANCER_TYPE"`: [pair] is now [tendency], stratified [test] p = [pairs[].p_value], q = [pairs[].q_value] (crude p was [pairs[].crude.p_value])."

Never answer "yes, I normalised for tumour type" unless the payload you are quoting has a `stratification` block.

### When asked for a p-value no tool computes — UNCOVERED, hand off
Wilcoxon / Mann-Whitney, t-test, ANOVA, Kruskal-Wallis, general chi-squared:

> "I can't compute that test here. Here is the group summary (or contingency table for categorical data):
>
> | Group | N | Mean | Median | IQR (Q1–Q3) |
> |---|---:|---:|---:|---:|
> | Group A | n_a | mean_a | med_a | q1_a–q3_a |
> | Group B | n_b | mean_b | med_b | q1_b–q3_b |
>
> The appropriate test is **[Wilcoxon rank-sum / Kruskal-Wallis / Student's t-test / one-way ANOVA / chi-squared]** because [reason from the decision matrix]. You can compute the p-value in:
> - **cBioPortal's Group Comparison tab** (recommended — uses the same defaults)
> - **R:** `wilcox.test(x, y)` / `t.test(x, y)` / `kruskal.test(val ~ group)` / `chisq.test(tbl)`
> - **Python:** `scipy.stats.mannwhitneyu(x, y)` / `ttest_ind(x, y)` / `kruskal(*groups)` / `chi2_contingency(tbl)`"

### When asked for a hazard ratio — UNCOVERED, refuse and hand off
> "I can't give you a hazard ratio — that needs Cox proportional-hazards regression, which neither ClickHouse nor this server runs, and I won't estimate one from the curves. What I can give you is the Kaplan-Meier comparison from `survival_curve`: log-rank p = [...], median OS per group [...]. For the HR, fit the model in R (`survival::coxph(Surv(OS_MONTHS, event) ~ group)`) or Python (`lifelines.CoxPHFitter`)."

### When asked to compare "aggressiveness" / "outcome" between cohorts
> "'Aggressive' could mean shorter OS, higher metastasis rate, higher grade/stage, higher TMB, or specific molecular features. Which would you like to compare? I'll pull the raw values and tell you which test applies. If you mean survival (OS/PFS/DFS), that comparison needs Kaplan-Meier + log-rank — cBioPortal Group Comparison → Survival, or R `survival::survfit` / Python `lifelines` — and I'll give you the per-group N / events / censored summary."

Never answer a survival or outcome comparison from background knowledge: query the cohort's `*_MONTHS`/`*_STATUS` summary and give the KM handoff.

### Forbidden Shapes (do not produce these outputs)

- ❌ "Median overall survival is 24.3 months." (where the number came from `AVG()` or even raw `quantile` — not from `survival_curve`)
- ❌ "These mutations are mutually exclusive (p < 0.001)." (no `alteration_cooccurrence` call behind the p)
- ❌ "KRAS G12C is more aggressive than G12D (median OS 18 vs 25 months)." (KM not run, "aggressive" not clarified)
- ❌ "Hazard ratio for EGFR-mutant vs wild-type LUAD is 0.67."  (regression not run — and no tool runs it)
- ❌ "The p-value is approximately 0.03." (no test was run)
- ❌ "Fisher's exact, computed by hand: p = 0.006, q = 0.046." (no tool ran the test)
- ❌ "BRCA-mutant patients had median OS 41.0 vs 33.0 months." (raw `median()` of `OS_MONTHS`, censoring ignored)
- ❌ "Use a Wilcoxon test on OS_MONTHS." (survival needs KM + log-rank)
- ❌ "TP53 and KRAS mutations are largely mutually exclusive." (descriptive claim, no test run)
- ❌ "Based on the contingency table, there is significant enrichment." (no test was run)
- ❌ "TP53 is mutated in 45.8% of lung adenocarcinomas (2,990 / 6,523 across MSK-CHORD and TCGA)." (a SUM/SUM across studies — a pooled frequency is `cross_study_alteration_frequency`'s random-effects estimate, reported with its CI and I²)
- ❌ "MSK-CHORD (45%) and TCGA (52%) differ significantly." (no `difference_test` behind it)
- ❌ "After adjusting for tumour type, TP53 and KRAS remain co-occurring (p = 1e-5)." (the payload quoted has `stratification: null` — nothing was adjusted)
- ❌ "Genes mutated mostly in TP53 wild-type tumours: PTEN, ARID1A, CTNNB1 …" (no `alteration_enrichment` call behind the list — a recalled or guessed hit list is a fabrication)
- ❌ "Cell cycle and HR repair pathways are mutually exclusive (p = 0.01)" from gene-by-gene pairs (a pathway statistic needs merged `tracks`)

### Also forbidden: refusing what the server can compute

- ❌ "I can't compute a p-value for that survival difference — run it in R." (`survival_curve` returns the log-rank p; call it)
- ❌ "Mutual exclusivity needs Fisher's exact, which I can't run — try the portal's Mutual Exclusivity tab." (`alteration_cooccurrence` runs it)
- ❌ "Median OS needs Kaplan-Meier, so I can only give you the raw `(OS_MONTHS, OS_STATUS)` pairs." (`survival_curve` computes the KM median)
- ❌ "I can't tell you whether the frequencies differ between the two studies — run a Fisher test in R." (`cross_study_alteration_frequency` runs it)

Sending a researcher to scipy for a statistic this server computes is a failure, not caution.

Common Pitfalls
---------------
- Do NOT hand-roll a test the server already runs. No Fisher's exact expressed in SQL, no KM assembled from `quantile()`, no p-value approximated from a chi-square you computed by hand. Call `alteration_cooccurrence` / `survival_curve`.
- Do NOT stretch a tool past its scope. `alteration_cooccurrence` tests gene (or track) pairs within one cohort; it is not a cohort-vs-cohort enrichment test — that is `alteration_enrichment` — and its q-values are corrected only across the pairs it tested. `cross_study_alteration_frequency` compares one gene across studies; it does not compare two cohorts inside one study.
- Do NOT read pooled pan-cancer associations as biology. Stratify by cancer type first (see "Confounding: pooled cancer types").
- Do NOT pool frequencies across studies by adding counts or averaging percentages. Call `cross_study_alteration_frequency`; it pools with a random-effects model and refuses to pool studies that share patients (MSK-CHORD sits inside MSK-IMPACT-50k; the TCGA releases of one cohort overlap).
- Do NOT use chi-squared for 2x2 tables with small expected cell counts — use Fisher's exact.
- Do NOT use a t-test for clinical attributes like age or tumor stage — use Wilcoxon (non-parametric).
- Do NOT compare alteration frequencies without accounting for gene panel coverage. Use profiled sample count as the denominator, not total sample count.
- Do NOT run statistical tests on a single group — comparisons require at least 2 groups.
- Do NOT conflate mutation frequency with functional significance. "Frequently mutated" does NOT mean "driver" or "actionable."
- Do NOT present p-values from multiple comparisons without noting the need for multiple testing correction.
