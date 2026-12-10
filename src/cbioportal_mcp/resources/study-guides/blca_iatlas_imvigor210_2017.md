# Metastatic Bladder Urothelial Carcinoma (IMvigor210, iAtlas Harmonized)

**Study ID:** `blca_iatlas_imvigor210_2017`

## Overview
Baseline (pre-atezolizumab) tumors from the IMvigor210 phase II trial of atezolizumab in locally advanced or metastatic urothelial carcinoma, reprocessed by iAtlas. 347 patients, one sample each (`SAMPLE_COUNT = 1`, `SAMPLE_TREATMENT = Pre` for all). Whole-exome mutations and RNA-seq (`rna_seq_mrna`, `rna_seq_mrna_median_Zscores`) for all 347 samples. There are no same-patient pairs.

## `SAMPLE_TYPE` does not say where the tissue came from

`SAMPLE_TYPE` is `Metastasis` for 325 samples and blank for 22; `METASTASIZED` is `TRUE` for the same 325 and blank for 22. These record the patient's disease stage at trial entry (every patient had locally advanced or metastatic disease), not whether the biopsied tissue was the primary tumor or a metastasis. 176 samples biopsied from the bladder are labelled `Metastasis`.

The trial publications report that many baseline tissues were primary tumors. For example, Balar et al., Lancet 2017 (cohort 1, 119 patients) reported 72 (61%) primary-tumor and 47 (39%) metastatic samples.

Use `BIOPSY_SITE` for tissue origin:

| `BIOPSY_SITE` | Samples | Reading |
|---|---|---|
| Bladder | 194 | Most likely primary-tumor tissue |
| Kidney | 67 | Most likely upper-tract (renal pelvis) urothelial tissue, often primary |
| Lung | 10 | Metastasis |
| Liver | 5 | Metastasis |
| (blank) | 71 | Unknown |

```sql
SELECT b.attribute_value AS biopsy_site, s.attribute_value AS sample_type, count() AS samples
FROM clinical_data_derived b
JOIN clinical_data_derived s ON b.sample_unique_id = s.sample_unique_id
WHERE b.cancer_study_identifier = 'blca_iatlas_imvigor210_2017'
  AND s.cancer_study_identifier = 'blca_iatlas_imvigor210_2017'
  AND b.attribute_name = 'BIOPSY_SITE' AND s.attribute_name = 'SAMPLE_TYPE'
GROUP BY biopsy_site, sample_type
ORDER BY biopsy_site, sample_type;
```

**When asked about primary vs metastatic samples:** don't say the study has no primary tumors. Explain that `SAMPLE_TYPE` reflects disease stage, offer the `BIOPSY_SITE` grouping (bladder/kidney vs lung/liver) as the closest tissue-origin split, and say that the database doesn't record a primary-vs-metastasis flag for the biopsy itself. If the user cites the trial paper's sample breakdown, treat it as consistent with this, not as a contradiction.

## Clinical outcome attributes
`OS_MONTHS` / `OS_STATUS`, `RESPONSE`, `RESPONDER`, `CLINICAL_BENEFIT` and `PROGRESSION` are available. For response or survival comparisons, return the counts and hand off the test to cBioPortal Group Comparison (see `cbioportal://statistical-tests-guide`).
