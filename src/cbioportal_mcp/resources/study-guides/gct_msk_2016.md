# Germ Cell Tumors (MSK, J Clin Oncol 2016)

**Study ID:** `gct_msk_2016`
**Publication:** [Bagrodia et al., 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC5477828/)
**Source definitions:** [DataHub clinical files](https://github.com/cBioPortal/datahub/tree/master/public/gct_msk_2016)

This is a selected cohort of advanced germ-cell tumors sequenced by whole-exome
or targeted sequencing. It includes testicular and mediastinal primaries,
seminoma and nonseminoma, and specimens collected before and after chemotherapy.
Query current counts; the cohort is not a population registry or a prospective
validation set for a treatment-response predictor.

## Which attributes answer which question?

| Attribute | Level | Meaning |
|---|---|---|
| `OVERALL_PATIENT_HISTOLOGY` | Patient | Overall disease classification. Keep `SEM`, `NSGCT` and `NSGCT (SEM + elevated AFP)` distinct. A SEM-labelled specimen does not override this field. |
| `CHEMO_RESISTANT` | Patient | Recorded resistance classification (`Yes` / `No`), not a response predicted from a specimen. Missing is unknown, not `No`. |
| `PRIMARY_SITE` | Sample | Where the cancer originated. Use `Mediastinum` to select a mediastinal primary, even when the specimen is metastatic. |
| `METASTATIC_SITE` | Sample | Recorded metastatic site; values can include lymph-node qualifiers. A mediastinal metastasis does not establish a mediastinal primary. |
| `ONCOTREE_CODE` | Sample | Specimen classification, separate from overall patient histology. `SEM` alone does not establish primary mediastinal seminoma. |
| `DETAILED_SAMPLE_HISTOLOGY_CATEGORY`, `SAMPLE_DETAILED_SUBHISTOLOGIES` | Sample | More detailed specimen descriptions; do not substitute for overall patient histology. |
| `SPECIMEN_COLLECTION_PRE_OR_POST_CHEMO` | Sample | `pre` / `post` chemotherapy sampling. Keep blank or unrecognized values as unknown. This is not a full treatment timeline. |
| `SAMPLE_TYPE` | Sample | Primary versus metastatic specimen. It does not identify the primary organ. |
| `OS_STATUS`, `VITAL_STATUS`, `FOLLOW_UP_TIME_MONTHS`, `DFS_STATUS`, `DFS_MONTHS`, `TIME_TO_PROGRESSION_OF_DISEASE` | Patient | Recorded outcome/follow-up fields. Check publication definitions before a survival analysis. |

**Do not assume `OS_MONTHS` exists in this study.** Inspect available fields and
do not treat the recorded outcome and follow-up fields as interchangeable.

## Primary mediastinal seminoma: join origin to overall histology

Use sample-level `PRIMARY_SITE` and patient-level `OVERALL_PATIENT_HISTOLOGY`
within the same study. Count distinct patients, not joined rows. First inspect
the distinct labels and check that each patient has one overall histology value.
Keep missing histology visible instead of silently dropping it.

```sql
WITH origin AS (
    SELECT DISTINCT patient_unique_id
    FROM clinical_data_derived
    WHERE cancer_study_identifier = 'gct_msk_2016'
      AND attribute_name = 'PRIMARY_SITE'
      AND lower(trim(attribute_value)) = 'mediastinum'
), histology AS (
    SELECT DISTINCT patient_unique_id, attribute_value
    FROM clinical_data_derived
    WHERE cancer_study_identifier = 'gct_msk_2016'
      AND attribute_name = 'OVERALL_PATIENT_HISTOLOGY'
)
SELECT coalesce(nullif(histology.attribute_value, ''), 'Unknown') AS overall_histology,
       count(DISTINCT origin.patient_unique_id) AS patients
FROM origin
LEFT JOIN histology ON origin.patient_unique_id = histology.patient_unique_id
GROUP BY overall_histology
ORDER BY overall_histology;
```

The `SEM` row answers the seminoma question. Do not sum all histologies and call
that seminoma. Do not select this group using `METASTATIC_SITE`, the organ named
in a study's top-level cancer type, or the specimen's `ONCOTREE_CODE` alone.
For metastatic-site questions, inspect values and use a case-insensitive match
that includes qualifiers, then report the corresponding `PRIMARY_SITE` values.

## Treatment timing and resistance are separate dimensions

For resistance comparisons, join the patient attribute `CHEMO_RESISTANT` to the
sample attribute `SPECIMEN_COLLECTION_PRE_OR_POST_CHEMO` using patient identity
within this study. Report `pre`, `post` and unknown separately, alongside the
resistance labels and patient/sample denominators. Keep duplicate specimens
from multiplying patient counts; inspect whether patients span timing groups
before combining groups.

A molecular association measured in a post-treatment specimen is not by itself
a pretreatment predictor. Do not infer a treatment date from a specimen label,
or interpret missing treatment records as no treatment. Refer to
`cbioportal://treatment-guide` for studies with actual event timelines.

## Interpretation limits

- Keep mediastinal seminoma separate from mediastinal nonseminoma. The paper's
  TP53 findings in mediastinal nonseminoma do not establish the same finding in
  mediastinal seminoma.
- Report the retrieved subgroup size. A rare subgroup in this selected cohort
  does not independently validate a response model or estimate a population's
  response rate.
- Use profile-specific sequencing coverage denominators for mutation, deletion
  and amplification comparisons. A missing measurement is not a wild-type call.
- Other studies, including TCGA releases or broad MSK cohorts, may overlap or
  use different definitions. Study-scoped patient IDs do not prove that people
  are distinct across studies. Establish a documented mapping before pooling.
- These queries support research; they do not choose a patient's treatment.
