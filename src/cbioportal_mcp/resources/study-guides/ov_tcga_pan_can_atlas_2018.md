# Ovarian Serous Cystadenocarcinoma (TCGA, PanCancer Atlas)

**Study ID:** `ov_tcga_pan_can_atlas_2018`

See `_tcga_pancan_template.md` for common TCGA clinical attributes.

## Study-Specific Attributes

### Histology
| Attribute | Description | Values (samples) |
|-----------|-------------|--------|
| `GRADE` | Histologic grade | G3 400, G2 65, GX 7, G1 5, GB 2, G4 1, blank 105 |
| `CANCER_TYPE_DETAILED` | Histology | Serous Ovarian Cancer (all 585) |

### Not available in this study
- **Platinum sensitivity**: not in this study, but `ov_tcga_pub` has it for the same patients. See [Treatment Response](#treatment-response).
- **Residual disease**: no surgical-outcome attribute.
- **BRCA / HRD status**: no clinical status attributes. Derive BRCA1/BRCA2 status from mutation (somatic calls only) and CNA data; there is no HRD score.
- `AJCC_PATHOLOGIC_TUMOR_STAGE` is blank for all samples. `SUBTYPE` is `OV` (177) or blank (408) and carries no molecular subtype.

## Treatment Response

For "does gene X affect response to chemotherapy / platinum", use `ov_tcga_pub` (Ovarian Serous Cystadenocarcinoma, TCGA, Nature 2011; 489 patients, one sample each). It has the response labels and, for every one of those samples, copy number (`gistic`) and microarray expression (`mrna`), so no cross-study join is needed.

| Study | Where | Values (patients) |
|---|---|---|
| `ov_tcga_pub` | clinical attribute `PLATINUM_STATUS` | Sensitive 197, Resistant 90, Tooearly 58, blank 144 |
| `ov_tcga_pub` | clinical attribute `PRIMARY_THERAPY_OUTCOME_SUCCESS` | Complete Response 276, Partial Response 57, Progressive Disease 37, Stable Disease 25, blank 94 |
| `ov_tcga_pan_can_atlas_2018` | event key `PRIMARY_THERAPY_OUTCOME_SUCCESS` in `clinical_event_data_derived` | 154 patients: Complete Remission/Response 126, Stable Disease 12, Partial Remission/Response 9, Progressive Disease 7 |

Both `ov_tcga_pub` attributes are patient-level (`sample_unique_id` is empty), so join through `sample_derived`:

```sql
SELECT c.attribute_value AS platinum_status,
       count() AS samples,
       countIf(g.alteration_value = '2') AS amplified,
       countIf(g.alteration_value = '1') AS gained,
       countIf(g.alteration_value = '0') AS neutral,
       countIf(g.alteration_value = '-1') AS shallow_loss,
       countIf(g.alteration_value = '-2') AS deep_deletion
FROM clinical_data_derived c
JOIN sample_derived s ON s.patient_unique_id = c.patient_unique_id
JOIN genetic_alteration_derived g ON g.sample_unique_id = s.sample_unique_id
WHERE c.cancer_study_identifier = 'ov_tcga_pub' AND c.attribute_name = 'PLATINUM_STATUS'
  AND c.attribute_value IN ('Sensitive', 'Resistant')
  AND g.cancer_study_identifier = 'ov_tcga_pub' AND g.hugo_gene_symbol = 'CCNE1'
  AND g.profile_type = 'gistic'
GROUP BY platinum_status
```

Report the counts and hand the test off (`cbioportal://statistical-tests-guide`); a group comparison on `PLATINUM_STATUS` in `ov_tcga_pub` runs it on the page.

## Key Genes
| Gene | Frequency | Notes |
|------|-----------|-------|
| TP53 | ~96% | Near-universal in high-grade serous |
| BRCA1 | ~10% germline | PARP inhibitor sensitivity |
| BRCA2 | ~6% germline | PARP inhibitor sensitivity |
| NF1 | ~4% | RAS pathway |
| RB1 | ~2% | Cell cycle |
| CDK12 | ~3% | DNA repair |

## Notes
- High-grade serous ovarian cancer (HGSOC) is genomically distinct from other ovarian subtypes
- TP53 is mutated in virtually all HGSOC
- BRCA1/2 mutations (germline or somatic) predict PARP inhibitor response
- HRD score predicts platinum and PARP sensitivity even without BRCA mutation
- Copy number alterations more prominent than mutations (except TP53)
