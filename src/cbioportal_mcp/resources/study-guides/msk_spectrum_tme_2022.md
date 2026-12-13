# Ovarian Cancer - MSK SPECTRUM (MSK, Nature 2022)

**Study ID:** `msk_spectrum_tme_2022`
**Cancer Type:** High-grade serous ovarian cancer (HGSOC), untreated at sampling
**Publication:** Vázquez-García, Uhlitz, Ceglia et al., Nature 2022

## Overview

Multi-region, multi-modal profiling of 42 HGSOC patients: whole-genome sequencing, MSK-IMPACT targeted sequencing, single-cell RNA-seq, digital histopathology and multiplexed immunofluorescence. The single-cell RNA-seq is not in this database. It is the `spectrum` dataset in Cell Explorer (https://cell-explorer.cbioportal.org/view?dataset=spectrum). Here it appears only as cell-type and cell-cycle generic assay profiles.

- **Patients:** 42. **Samples:** 82 (Metastasis 51, Primary 31).
- **Sequencing (`GENE_PANEL`):** WGS 40 samples, IMPACT468 35, IMPACT505 7. WGS samples are whole-genome, not exome.
- **Two sample-ID styles per patient:** MSK-IMPACT samples look like `P-0039615-T01-IM6`; WGS samples look like `SHAH_H000004_T09_01_WG01`. Both belong to the same `patient_unique_id` (`msk_spectrum_tme_2022_P-0039615`). Count patients with `patient_unique_id`, not by parsing sample IDs.

## Linking to Cell Explorer (single-cell data)

Cell Explorer's `donor_id` (`SPECTRUM-OV-002` … `SPECTRUM-OV-118`) is the patient attribute **`PATIENT_DISPLAY_NAME`** here. Every patient has exactly one value. `PATIENT_ISABL_ID` (`SHAH_H000004`) is the WGS pipeline ID.

```sql
SELECT DISTINCT patient_unique_id, attribute_value AS donor_id
FROM clinical_data_derived
WHERE cancer_study_identifier = 'msk_spectrum_tme_2022'
  AND attribute_name = 'PATIENT_DISPLAY_NAME'
ORDER BY donor_id;
```

Example: `msk_spectrum_tme_2022_P-0039615` is `SPECTRUM-OV-002`, and `P-0039726` is `SPECTRUM-OV-003`.

**Never pair patients and donors by list position, sort order, or cell counts.** The order of `P-` IDs has no relation to the `SPECTRUM-OV` numbers. Always join on `PATIENT_DISPLAY_NAME`. If that attribute is unavailable, say the two datasets can't be linked rather than inventing a mapping.

## Clinical Attributes

| Attribute | Level | Notes |
|-----------|-------|-------|
| `PATIENT_DISPLAY_NAME` | Patient | `SPECTRUM-OV-xxx`, same as Cell Explorer `donor_id` |
| `PATIENT_ISABL_ID` | Patient | `SHAH_H…` WGS pipeline ID |
| `SAMPLE_TYPE` | Sample | Primary / Metastasis |
| `TUMOR_SUPERSITE`, `TUMOR_SUBSITE`, `TUMOR_SITE_SAMPLE`, `TUMOR_MEGASITE` | Sample | Anatomic site of the sample (Adnexa, Omentum, Peritoneum, Bowel, …) |
| `GENE_PANEL` | Sample | WGS / IMPACT468 / IMPACT505 |
| `CONSENSUS_SIGNATURE`, `WGS_SIGNATURE` | Sample | Mutational-signature subtype (e.g. FBI) |
| `CONSENSUS_HR_STATUS` | Sample | HR status (e.g. HRP) |
| `TUMOR_PURITY`, `TMB_NONSYNONYMOUS`, `MUTATION_COUNT`, `FRACTION_GENOME_ALTERED`, `MSI_SCORE` | Sample | Per-sample genomics |

There are no survival attributes.

## Interpretation Notes

- TP53 is mutated in 81 of 82 samples, so "TP53 mutant vs wild-type" comparisons are not possible in this cohort.
- Recurrent non-TP53 mutations are rare (LATS1 6, NOTCH2 6, MGA/RB1/CDK12/FAT1 4 samples each). Report them as counts. Groups this small can't support correlation claims; hand any test off to cBioPortal group comparison.
- `TMB_NONSYNONYMOUS` and `MUTATION_COUNT` are not comparable between WGS and IMPACT samples. Median TMB is 0.07 for WGS, 3.46 for IMPACT468 and 5.74 for IMPACT505. Any TMB difference by site, subtype or gene status mixes in this platform effect unless you compare within one `GENE_PANEL`.
