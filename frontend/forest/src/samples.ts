/**
 * Baked-in payloads for the offline preview path (`forest.html?preview=1&case=...`).
 * These are REAL `cross_study_alteration_frequency` results captured from the public
 * cBioPortal deployment on 2026-09-03 (provenance stripped), not synthetic data:
 *   example    - TP53 in lung adenocarcinoma, MSK-CHORD vs TCGA PanCancer (the worked example)
 *   many       - TP53 across the 16 LUAD-bearing non-redundant studies (one below min_profiled)
 *   overlap    - two TCGA releases of the same LUAD cohort (pooling blocked)
 *   notcovered - TTN, which is not on the MSK-IMPACT panels (not_covered row)
 * Regenerate from a live payload rather than editing by hand.
 */

export const SAMPLES: Record<string, unknown> = {
  "example": {
    "kind": "cross_study_frequency",
    "gene": "TP53",
    "alteration": "mutation",
    "unit": "sample",
    "min_profiled": 10,
    "preference": null,
    "cancer_type": {
      "requested": [
        "LUAD"
      ],
      "codes": [
        "LUAD"
      ],
      "names": [
        "Lung Adenocarcinoma"
      ],
      "include_subtypes": true
    },
    "filter": null,
    "studies": [
      {
        "study_id": "msk_chord_2024",
        "name": "MSK-CHORD (MSK, Nature 2024)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 5957,
          "profiled": 5957,
          "altered": 2695
        },
        "patients": {
          "cohort": 5957,
          "profiled": 5957,
          "altered": 2695
        },
        "frequency_pct": 45.2,
        "ci95": [
          44.0,
          46.5
        ],
        "weight_pct": 54.2,
        "panels": [
          "IMPACT-HEME-400",
          "IMPACT341",
          "IMPACT410",
          "IMPACT468",
          "IMPACT505"
        ],
        "sample_types": {
          "Primary": 3715,
          "Metastasis": 2133,
          "Unknown": 80,
          "Local Recurrence": 29
        },
        "status": "included"
      },
      {
        "study_id": "luad_tcga_pan_can_atlas_2018",
        "name": "Lung Adenocarcinoma (TCGA, PanCancer Atlas)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 566,
          "profiled": 566,
          "altered": 295
        },
        "patients": {
          "cohort": 566,
          "profiled": 566,
          "altered": 295
        },
        "frequency_pct": 52.1,
        "ci95": [
          48.0,
          56.2
        ],
        "weight_pct": 45.8,
        "panels": [
          "WES"
        ],
        "sample_types": {
          "Primary": 566
        },
        "status": "included"
      }
    ],
    "studies_without_cohort": [],
    "pooled": {
      "method": "random_effects_dersimonian_laird",
      "scale": "logit",
      "k": 2,
      "studies": [
        "msk_chord_2024",
        "luad_tcga_pan_can_atlas_2018"
      ],
      "frequency_pct": 48.4,
      "ci95": [
        41.7,
        55.1
      ],
      "fixed_effect_pct": 45.8,
      "fixed_effect_ci95": [
        44.6,
        47.1
      ],
      "n_altered": 2990,
      "n_profiled": 6523
    },
    "heterogeneity": {
      "q": 9.805,
      "df": 1,
      "p_value": 0.00174,
      "i2_pct": 89.8,
      "tau2": 0.0342
    },
    "difference_test": {
      "test": "chi_square_homogeneity",
      "statistic": 9.853,
      "df": 1,
      "p_value": 0.0017,
      "k": 2
    },
    "overlap": {
      "checked": true,
      "pairs": [],
      "excluded": [],
      "pooling_blocked": false
    },
    "warnings": [
      "High between-study heterogeneity (I² = 89.8%, p = 0.00174). The studies differ in design: msk_chord_2024 (IMPACT-HEME-400/IMPACT341/IMPACT410/IMPACT468…; Primary 3715, Metastasis 2133); luad_tcga_pan_can_atlas_2018 (WES; Primary 566). Report the per-study rates as the headline; the pooled value is a summary of these studies, not a population estimate."
    ],
    "notes": [
      "Counting unit: samples. frequency_pct = altered samples / samples profiled for TP53 (MUTATION_EXTENDED) within each study's cohort; both grains are reported per study. Pass unit='patient' for prevalence / fraction-of-patients questions.",
      "Per-study rows are the primary result. The pooled value is a DerSimonian-Laird random-effects meta-analytic proportion (logit scale) over the non-overlapping included studies, not a sum of counts; report it with its CI and I².",
      "Cancer type: OncoTree ['LUAD'] matched per sample on ONCOTREE_CODE (fallbacks per row in cohort_key)."
    ]
  },
  "many": {
    "kind": "cross_study_frequency",
    "gene": "TP53",
    "alteration": "mutation",
    "unit": "sample",
    "min_profiled": 10,
    "preference": null,
    "cancer_type": {
      "requested": [
        "LUAD"
      ],
      "codes": [
        "LUAD"
      ],
      "names": [
        "Lung Adenocarcinoma"
      ],
      "include_subtypes": true
    },
    "filter": null,
    "studies": [
      {
        "study_id": "msk_impact_50k_2026",
        "name": "MSK-IMPACT 50K Clinical Sequencing Cohort (MSK, Cancer Cell 2026)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 6254,
          "profiled": 6254,
          "altered": 3093
        },
        "patients": {
          "cohort": 5224,
          "profiled": 5224,
          "altered": 2616
        },
        "frequency_pct": 49.5,
        "ci95": [
          48.2,
          50.7
        ],
        "weight_pct": 9.3,
        "panels": [
          "IMPACT341",
          "IMPACT410",
          "IMPACT468",
          "IMPACT505"
        ],
        "sample_types": {
          "Primary": 3725,
          "Metastasis": 2445,
          "Unknown": 63,
          "Local Recurrence": 21
        },
        "status": "included"
      },
      {
        "study_id": "luad_tcga_pan_can_atlas_2018",
        "name": "Lung Adenocarcinoma (TCGA, PanCancer Atlas)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 566,
          "profiled": 566,
          "altered": 295
        },
        "patients": {
          "cohort": 566,
          "profiled": 566,
          "altered": 295
        },
        "frequency_pct": 52.1,
        "ci95": [
          48.0,
          56.2
        ],
        "weight_pct": 8.9,
        "panels": [
          "WES"
        ],
        "sample_types": {
          "Primary": 566
        },
        "status": "included"
      },
      {
        "study_id": "luad_oncosg_2020",
        "name": "Lung Adenocarcinoma (OncoSG, Nat Genet 2020)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 305,
          "profiled": 302,
          "altered": 109
        },
        "patients": {
          "cohort": 305,
          "profiled": 302,
          "altered": 109
        },
        "frequency_pct": 36.1,
        "ci95": [
          30.9,
          41.7
        ],
        "weight_pct": 8.5,
        "panels": [
          "WES"
        ],
        "sample_types": null,
        "status": "included"
      },
      {
        "study_id": "lung_nci_2022",
        "name": "Lung Cancer in Never Smokers (NCI, Nature Genetics 2021)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 232,
          "profiled": 232,
          "altered": 36
        },
        "patients": {
          "cohort": 232,
          "profiled": 232,
          "altered": 36
        },
        "frequency_pct": 15.5,
        "ci95": [
          11.4,
          20.7
        ],
        "weight_pct": 7.6,
        "panels": [
          "WES"
        ],
        "sample_types": null,
        "status": "included"
      },
      {
        "study_id": "luad_broad",
        "name": "Lung Adenocarcinoma (Broad, Cell 2012)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 183,
          "profiled": 183,
          "altered": 95
        },
        "patients": {
          "cohort": 183,
          "profiled": 183,
          "altered": 95
        },
        "frequency_pct": 51.9,
        "ci95": [
          44.7,
          59.0
        ],
        "weight_pct": 8.1,
        "panels": [
          "WES"
        ],
        "sample_types": null,
        "status": "included"
      },
      {
        "study_id": "luad_tsp",
        "name": "Lung Adenocarcinoma (TSP, Nature 2008)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 163,
          "profiled": 163,
          "altered": 64
        },
        "patients": {
          "cohort": 163,
          "profiled": 163,
          "altered": 64
        },
        "frequency_pct": 39.3,
        "ci95": [
          32.1,
          46.9
        ],
        "weight_pct": 7.9,
        "panels": [
          "WUSTL-DFCI_623"
        ],
        "sample_types": null,
        "status": "included"
      },
      {
        "study_id": "luad_cptac_2020",
        "name": "Lung Adenocarcinoma (CPTAC, Cell 2020)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 110,
          "profiled": 110,
          "altered": 59
        },
        "patients": {
          "cohort": 110,
          "profiled": 110,
          "altered": 59
        },
        "frequency_pct": 53.6,
        "ci95": [
          44.4,
          62.7
        ],
        "weight_pct": 7.5,
        "panels": [
          "WES"
        ],
        "sample_types": null,
        "status": "included"
      },
      {
        "study_id": "luad_cas_2020",
        "name": "Lung Adenocarcinoma (CAS, Cell 2020)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 103,
          "profiled": 103,
          "altered": 53
        },
        "patients": {
          "cohort": 103,
          "profiled": 103,
          "altered": 53
        },
        "frequency_pct": 51.5,
        "ci95": [
          41.9,
          60.9
        ],
        "weight_pct": 7.4,
        "panels": [
          "WES"
        ],
        "sample_types": null,
        "status": "included"
      },
      {
        "study_id": "nsclc_mskcc_2018",
        "name": "Non-Small Cell Lung Cancer (MSK, Cancer Cell 2018)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 75,
          "profiled": 75,
          "altered": 42
        },
        "patients": {
          "cohort": 75,
          "profiled": 75,
          "altered": 42
        },
        "frequency_pct": 56.0,
        "ci95": [
          44.7,
          66.7
        ],
        "weight_pct": 6.8,
        "panels": [
          "WES"
        ],
        "sample_types": null,
        "status": "included"
      },
      {
        "study_id": "mixed_allen_2018",
        "name": "MSS Mixed Solid Tumors (Broad/Dana-Farber, Nat Genet 2018)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 47,
          "profiled": 47,
          "altered": 25
        },
        "patients": {
          "cohort": 47,
          "profiled": 47,
          "altered": 25
        },
        "frequency_pct": 53.2,
        "ci95": [
          39.2,
          66.7
        ],
        "weight_pct": 5.9,
        "panels": [
          "WES"
        ],
        "sample_types": null,
        "status": "included"
      },
      {
        "study_id": "pog570_bcgsc_2020",
        "name": "Pan-cancer Analysis of Advanced and Metastatic Tumors (BCGSC, Nature Cancer 2020)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 46,
          "profiled": 46,
          "altered": 16
        },
        "patients": {
          "cohort": 46,
          "profiled": 46,
          "altered": 16
        },
        "frequency_pct": 34.8,
        "ci95": [
          22.7,
          49.2
        ],
        "weight_pct": 5.7,
        "panels": [
          "WES"
        ],
        "sample_types": {
          "Local Recurrence": 23,
          "Metastatic": 22,
          "Unknown": 1
        },
        "status": "included"
      },
      {
        "study_id": "ccle_genentech_2014",
        "name": "Cancer Cell Line Encyclopedia (Genentech, Nat biotech 2014)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 38,
          "profiled": 38,
          "altered": 27
        },
        "patients": {
          "cohort": 38,
          "profiled": 38,
          "altered": 27
        },
        "frequency_pct": 71.1,
        "ci95": [
          55.2,
          83.0
        ],
        "weight_pct": 5.0,
        "panels": [
          "WES"
        ],
        "sample_types": null,
        "status": "included"
      },
      {
        "study_id": "pancan_pcawg_2020",
        "name": "Pan-cancer analysis of whole genomes (ICGC/TCGA, Nature 2020)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 34,
          "profiled": 34,
          "altered": 15
        },
        "patients": {
          "cohort": 34,
          "profiled": 34,
          "altered": 15
        },
        "frequency_pct": 44.1,
        "ci95": [
          28.9,
          60.5
        ],
        "weight_pct": 5.2,
        "panels": [
          "WES"
        ],
        "sample_types": {
          "Primary": 34
        },
        "status": "included"
      },
      {
        "study_id": "summit_2018",
        "name": "SUMMIT - Neratinib Basket Study (Multi-Institute, Nature 2018)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 25,
          "profiled": 17,
          "altered": 12
        },
        "patients": {
          "cohort": 25,
          "profiled": 17,
          "altered": 12
        },
        "frequency_pct": 70.6,
        "ci95": [
          46.9,
          86.7
        ],
        "weight_pct": 3.2,
        "panels": [
          "IMPACT341",
          "IMPACT410"
        ],
        "sample_types": null,
        "status": "included"
      },
      {
        "study_id": "metastatic_solid_tumors_mich_2017",
        "name": "Metastatic Solid Cancers (UMich, Nature 2017)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 13,
          "profiled": 13,
          "altered": 8
        },
        "patients": {
          "cohort": 13,
          "profiled": 13,
          "altered": 8
        },
        "frequency_pct": 61.5,
        "ci95": [
          35.5,
          82.3
        ],
        "weight_pct": 2.9,
        "panels": [
          "WES"
        ],
        "sample_types": {
          "Metastasis": 13
        },
        "status": "included"
      },
      {
        "study_id": "lung_smc_2016",
        "name": "Lung Cancer (SMC, Cancer Research 2016)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 7,
          "profiled": 7,
          "altered": 3
        },
        "patients": {
          "cohort": 2,
          "profiled": 2,
          "altered": 1
        },
        "frequency_pct": 42.9,
        "ci95": [
          15.8,
          75.0
        ],
        "weight_pct": null,
        "panels": [
          "WES"
        ],
        "sample_types": {
          "Metastasis": 5,
          "Primary": 2
        },
        "status": "below_min_profiled"
      }
    ],
    "studies_without_cohort": [],
    "pooled": {
      "method": "random_effects_dersimonian_laird",
      "scale": "logit",
      "k": 15,
      "studies": [
        "msk_impact_50k_2026",
        "luad_tcga_pan_can_atlas_2018",
        "luad_oncosg_2020",
        "lung_nci_2022",
        "luad_broad",
        "luad_tsp",
        "luad_cptac_2020",
        "luad_cas_2020",
        "nsclc_mskcc_2018",
        "mixed_allen_2018",
        "pog570_bcgsc_2020",
        "ccle_genentech_2014",
        "pancan_pcawg_2020",
        "summit_2018",
        "metastatic_solid_tumors_mich_2017"
      ],
      "frequency_pct": 46.9,
      "ci95": [
        41.2,
        52.7
      ],
      "fixed_effect_pct": 48.6,
      "fixed_effect_ci95": [
        47.5,
        49.7
      ],
      "n_altered": 3949,
      "n_profiled": 8183
    },
    "heterogeneity": {
      "q": 129.416,
      "df": 14,
      "p_value": 8.86e-21,
      "i2_pct": 89.2,
      "tau2": 0.1496
    },
    "difference_test": {
      "test": "chi_square_homogeneity",
      "statistic": 150.489,
      "df": 14,
      "p_value": 5.74e-25,
      "k": 15
    },
    "overlap": {
      "checked": true,
      "pairs": [],
      "excluded": [],
      "pooling_blocked": false
    },
    "warnings": [
      "High between-study heterogeneity (I² = 89.2%, p = 8.86e-21). The studies differ in design: msk_impact_50k_2026 (IMPACT341/IMPACT410/IMPACT468/IMPACT505; Primary 3725, Metastasis 2445); luad_tcga_pan_can_atlas_2018 (WES; Primary 566); luad_oncosg_2020 (WES); lung_nci_2022 (WES); luad_broad (WES); luad_tsp (WUSTL-DFCI_623); and 9 more. Report the per-study rates as the headline; the pooled value is a summary of these studies, not a population estimate."
    ],
    "notes": [
      "Counting unit: samples. frequency_pct = altered samples / samples profiled for TP53 (MUTATION_EXTENDED) within each study's cohort; both grains are reported per study. Pass unit='patient' for prevalence / fraction-of-patients questions.",
      "Per-study rows are the primary result. The pooled value is a DerSimonian-Laird random-effects meta-analytic proportion (logit scale) over the non-overlapping included studies, not a sum of counts; report it with its CI and I².",
      "Shown but excluded from pooling and the test (fewer than 10 profiled samples): lung_smc_2016.",
      "Cancer type: OncoTree ['LUAD'] matched per sample on ONCOTREE_CODE (fallbacks per row in cohort_key)."
    ]
  },
  "overlap": {
    "kind": "cross_study_frequency",
    "gene": "TP53",
    "alteration": "mutation",
    "unit": "sample",
    "min_profiled": 10,
    "preference": null,
    "cancer_type": {
      "requested": [
        "LUAD"
      ],
      "codes": [
        "LUAD"
      ],
      "names": [
        "Lung Adenocarcinoma"
      ],
      "include_subtypes": true
    },
    "filter": null,
    "studies": [
      {
        "study_id": "luad_tcga",
        "name": "Lung Adenocarcinoma (TCGA, Firehose Legacy)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 586,
          "profiled": 230,
          "altered": 106
        },
        "patients": {
          "cohort": 584,
          "profiled": 230,
          "altered": 106
        },
        "frequency_pct": 46.1,
        "ci95": [
          39.8,
          52.5
        ],
        "weight_pct": null,
        "panels": [
          "WES"
        ],
        "sample_types": {
          "Primary": 584,
          "Recurrence": 2
        },
        "status": "overlap",
        "overlaps_with": "luad_tcga_pan_can_atlas_2018"
      },
      {
        "study_id": "luad_tcga_pan_can_atlas_2018",
        "name": "Lung Adenocarcinoma (TCGA, PanCancer Atlas)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 566,
          "profiled": 566,
          "altered": 295
        },
        "patients": {
          "cohort": 566,
          "profiled": 566,
          "altered": 295
        },
        "frequency_pct": 52.1,
        "ci95": [
          48.0,
          56.2
        ],
        "weight_pct": null,
        "panels": [
          "WES"
        ],
        "sample_types": {
          "Primary": 566
        },
        "status": "included"
      }
    ],
    "studies_without_cohort": [],
    "pooled": null,
    "heterogeneity": null,
    "difference_test": null,
    "overlap": {
      "checked": true,
      "pairs": [
        {
          "studies": [
            "luad_tcga",
            "luad_tcga_pan_can_atlas_2018"
          ],
          "shared_patients": 564,
          "shared_samples": 564
        }
      ],
      "excluded": [
        "luad_tcga"
      ],
      "pooling_blocked": true
    },
    "warnings": [
      "luad_tcga and luad_tcga_pan_can_atlas_2018 share 564 patients (same institutional ids): luad_tcga was excluded from pooling, luad_tcga_pan_can_atlas_2018 kept (larger profiled cohort). Per-study rows are unaffected."
    ],
    "notes": [
      "Pooled estimate and difference test not computed: 1 study eligible (need 2 with >= 10 profiled samples, not overlapping).",
      "Counting unit: samples. frequency_pct = altered samples / samples profiled for TP53 (MUTATION_EXTENDED) within each study's cohort; both grains are reported per study. Pass unit='patient' for prevalence / fraction-of-patients questions.",
      "Per-study rows are the primary result. The pooled value is a DerSimonian-Laird random-effects meta-analytic proportion (logit scale) over the non-overlapping included studies, not a sum of counts; report it with its CI and I².",
      "Cancer type: OncoTree ['LUAD'] matched per sample on ONCOTREE_CODE (fallbacks per row in cohort_key)."
    ]
  },
  "notcovered": {
    "kind": "cross_study_frequency",
    "gene": "TTN",
    "alteration": "mutation",
    "unit": "sample",
    "min_profiled": 10,
    "preference": null,
    "cancer_type": {
      "requested": [
        "LUAD"
      ],
      "codes": [
        "LUAD"
      ],
      "names": [
        "Lung Adenocarcinoma"
      ],
      "include_subtypes": true
    },
    "filter": null,
    "studies": [
      {
        "study_id": "msk_chord_2024",
        "name": "MSK-CHORD (MSK, Nature 2024)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 5957,
          "profiled": 0,
          "altered": 0
        },
        "patients": {
          "cohort": 5957,
          "profiled": 0,
          "altered": 0
        },
        "frequency_pct": null,
        "ci95": null,
        "weight_pct": null,
        "panels": [
          "IMPACT-HEME-400",
          "IMPACT341",
          "IMPACT410",
          "IMPACT468",
          "IMPACT505"
        ],
        "sample_types": {
          "Primary": 3715,
          "Metastasis": 2133,
          "Unknown": 80,
          "Local Recurrence": 29
        },
        "status": "not_covered"
      },
      {
        "study_id": "luad_tcga_pan_can_atlas_2018",
        "name": "Lung Adenocarcinoma (TCGA, PanCancer Atlas)",
        "cohort_key": "ONCOTREE_CODE",
        "samples": {
          "cohort": 566,
          "profiled": 566,
          "altered": 272
        },
        "patients": {
          "cohort": 566,
          "profiled": 566,
          "altered": 272
        },
        "frequency_pct": 48.1,
        "ci95": [
          44.0,
          52.2
        ],
        "weight_pct": null,
        "panels": [
          "WES"
        ],
        "sample_types": {
          "Primary": 566
        },
        "status": "included"
      }
    ],
    "studies_without_cohort": [],
    "pooled": null,
    "heterogeneity": null,
    "difference_test": null,
    "overlap": {
      "checked": true,
      "pairs": [],
      "excluded": [],
      "pooling_blocked": false
    },
    "warnings": [
      "TTN is not on any MUTATION_EXTENDED panel in msk_chord_2024: 5957 cohort samples, 0 profiled. Shown as not covered, not as 0%."
    ],
    "notes": [
      "Pooled estimate and difference test not computed: 1 study eligible (need 2 with >= 10 profiled samples, not overlapping).",
      "Counting unit: samples. frequency_pct = altered samples / samples profiled for TTN (MUTATION_EXTENDED) within each study's cohort; both grains are reported per study. Pass unit='patient' for prevalence / fraction-of-patients questions.",
      "Per-study rows are the primary result. The pooled value is a DerSimonian-Laird random-effects meta-analytic proportion (logit scale) over the non-overlapping included studies, not a sum of counts; report it with its CI and I².",
      "Cancer type: OncoTree ['LUAD'] matched per sample on ONCOTREE_CODE (fallbacks per row in cohort_key)."
    ]
  }
};
