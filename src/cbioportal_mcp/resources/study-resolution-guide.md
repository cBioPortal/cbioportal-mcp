# Study Resolution Guide

Use this guide when the user names a study, cohort, portal, or data source that may not exist in the connected cBioPortal deployment.

## Routing Triggers

Read this guide when the user mentions:
- PBTA, Pediatric Brain Tumor Atlas, pediatric cBioPortal, Kids First
- GENIE, AACR GENIE, MSK private or institutional cohorts
- "download study", "which study", "find cohort", "data from [portal]", or an unmatched `list_studies(search=...)`
- HTAN or an HTAN center (OHSU, MSK, Vanderbilt, …)
- "TCGA" for one disease, MSK-CHORD vs MSK-IMPACT, or comparing/pooling studies

## Core Rules

1. Resolve the requested study before proposing any substitute.
2. If not found, state so explicitly (see Workflow step 3). Never silently analyze a substitute cohort.
3. If the user agrees to a substitute, keep a one-line scope caveat whenever reporting numbers.

## Known External cBioPortal Instances

| User wording | External instance | Scope |
|---|---|---|
| PBTA, Pediatric Brain Tumor Atlas, pediatric brain tumors | https://pedcbioportal.kidsfirstdrc.org/ | Pediatric cancer and brain tumor cohorts |
| GENIE | https://genie.cbioportal.org/ | AACR GENIE (access varies by release/permissions) |
| MSK private / institutional cohorts | private institutional deployments | Not queryable from public cBioPortal |

## HTAN Studies

HTAN study ids carry the atlas code (`hta8`, `hta9`, …) rather than the center name, so `list_studies(search="OHSU HTAN")` returns nothing. Search `list_studies(search="HTAN")` and match by atlas code:

| Atlas code | Center | Study |
|---|---|---|
| `hta8` | MSK | `crc_hta8_htan_2024` |
| `hta9` | OHSU | `brca_hta9_htan_2022` ("Breast Cancer (HTAN, 2022)") |
| `hta11` | Vanderbilt | `crc_hta11_htan_2021` |

For HTAN imaging (Minerva, MxIF, H&E), continue with `cbioportal://external-resources-guide`.

## Study Resolution Workflow

1. Call `list_studies(search=...)` with the exact study/cohort phrase and close variants.
2. If a cancer type is mentioned, call `search_oncotree(search_term)` first.
3. If no match is found, check known external instances above, then say you could not find a study matching that name in this database. Never mention access/permissions or speculate why it is missing.
4. When proposing a substitute, state why and how its scope differs.

## Substitute-Cohort Answer Pattern

> I cannot query PBTA from this deployment. PBTA is available at https://pedcbioportal.kidsfirstdrc.org/. I can analyze `[substitute_study_id]` here, but results should not be interpreted as PBTA.

Scope caveat when reporting substitute numbers:
> Scope note: counts are from `[substitute_study_id]` in this deployment, not the requested cohort.

## Same Cohort, Several Releases

Releases of one cohort share patients:

| Cohort | Releases | Pick |
|---|---|---|
| TCGA, one disease | `<disease>_tcga`, `_tcga_pub`, `_tcga_pan_can_atlas_2018`, `_tcga_gdc` | `*_tcga_pan_can_atlas_2018` unless named otherwise |
| MSK clinical sequencing | `msk_chord_2024` ⊂ `msk_impact_50k_2026` | one of them, never both |

State which release you used. To compare or pool studies, call `cross_study_alteration_frequency`: it detects shared patients and keeps overlapping studies out of pooled estimates.

## Do Not

- Do not answer PBTA questions with `brain_cptac_2020` without a scope warning, or drop the warning in later turns.
- Do not claim a study does not exist.
