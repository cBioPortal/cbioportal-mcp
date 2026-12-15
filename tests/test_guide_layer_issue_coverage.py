import inspect

from cbioportal_mcp import server


def test_new_targeted_guides_are_registered_and_readable():
    server_source = inspect.getsource(server)

    assert "cbioportal://external-resources-guide" in server_source
    assert "cbioportal://gene-resolution-guide" in server_source
    assert "cbioportal://study-resolution-guide" in server_source

    assert "resource_definition" in server._external_resources_guide_text()
    assert "CD3D" in server._gene_resolution_guide_text()
    assert "These examples are not exhaustive" in server._gene_resolution_guide_text()
    assert "pedcbioportal.kidsfirstdrc.org" in server._study_resolution_guide_text()


def test_new_targeted_guides_stay_concise():
    targeted_guides = [
        server._external_resources_guide_text(),
        server._gene_resolution_guide_text(),
        server._study_resolution_guide_text(),
    ]

    for guide in targeted_guides:
        assert len(guide.split()) < 500


def test_system_prompt_routes_to_targeted_guides():
    prompt = server._load_resource("system-prompt.md")

    assert "cbioportal://study-resolution-guide" in prompt
    assert "cbioportal://gene-resolution-guide" in prompt
    assert "cbioportal://external-resources-guide" in prompt
    assert "PBTA" in prompt
    assert "CD3" in prompt
    assert "Minerva" in prompt


def test_system_prompt_routes_clinical_marker_status_to_attribute_guide():
    prompt = server._load_resource("system-prompt.md")

    assert "Clinical marker/status questions" in prompt
    assert "HER2-negative" in prompt
    assert "Do not infer marker status from molecular subtype" in prompt
    assert "Query the Requested Attribute, Not a Proxy" in prompt


def test_existing_guides_cover_open_issue_patterns():
    clinical = server._clinical_data_guide_text()
    mutation = server._mutation_frequency_guide_text()
    faq = server._faq_guide_text()
    pitfalls = server._common_pitfalls_guide_text()

    assert "Case-Insensitive Matching for Attribute Values" in clinical
    assert "Query the Requested Attribute, Not a Proxy" in clinical
    assert "HER2" in clinical

    assert "Promoter and Non-Coding Mutation Questions" in mutation
    assert "C228T" in mutation
    assert "all mutations in the gene" in mutation
    assert "Do not report all `TERT` mutation records as promoter mutations" in mutation

    assert "Clinical Actionability and OncoKB" in faq
    assert "polygenic risk scores" in faq
    assert "should not promise" in faq

    assert "FLAWED PREMISE OR NONEXISTENT DATA FIELD" in pitfalls
    assert "OUT-OF-SCOPE DRIFT AFTER USER PUSHBACK" in pitfalls
    assert "MISLEADING OUTPUT PROMISES" in pitfalls


def test_common_pitfalls_cover_ambiguous_acc_scope():
    pitfalls = server._common_pitfalls_guide_text()

    assert "AMBIGUOUS ACC / ADENOID CYSTIC CARCINOMA SCOPES" in pitfalls
    assert "salivary gland adenoid cystic carcinoma (`ACYC`)" in pitfalls
    assert "not every cancer abbreviated ACC" in pitfalls
    assert "do not mix in breast/lung/adrenal ACC rows" in pitfalls


def test_search_oncotree_matches_site_plus_histology_terms():
    results = server.search_oncotree.fn.__wrapped__("salivary adenoid cystic carcinoma")

    assert results[0]["code"] == "ACYC"
    assert results[0]["mainType"] == "Salivary Gland Cancer"


def test_common_pitfalls_cover_crc_sidedness_not_colon_vs_rectum():
    pitfalls = server._common_pitfalls_guide_text()

    assert "LEFT- VS RIGHT-SIDED COLORECTAL CANCER" in pitfalls
    assert "not the same as colon vs rectum" in pitfalls
    assert "I should not substitute colon-vs-rectum" in pitfalls
    assert "subsite-level" in pitfalls


def test_mutation_guide_defines_met_exon14_and_braf_classes():
    guide = server._load_resource("mutation-frequency-guide.md")

    assert "Standard Variant and Biomarker Definitions" in guide
    assert "codons 960-1012" in guide
    assert "D1010" in guide
    assert "X9%_splice" in guide  # named as the pattern not to use
    assert "msk_ch_*" in guide
    assert "Class II" in guide and "Class III" in guide
    assert "name the list you used" in guide


def test_clinical_guide_defines_her2_low_without_requiring_fish_for_ihc_1():
    guide = server._load_resource("clinical-data-guide.md")

    assert "HER2-low" in guide
    assert "IHC 1+ counts on its own" in guide
    assert "IHC 2+ with a negative ISH" in guide
    assert "HER2_IHC_SCORE" in guide and "HER2_FISH_STATUS" in guide
