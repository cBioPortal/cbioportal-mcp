import inspect

from cbioportal_mcp import server


def test_new_targeted_guides_are_registered_and_readable():
    server_source = inspect.getsource(server)

    assert "cbioportal://external-resources-guide" in server_source
    assert "cbioportal://gene-resolution-guide" in server_source
    assert "cbioportal://study-resolution-guide" in server_source

    assert "resource_definition" in server._load_resource("external-resources-guide.md")
    assert "CD3D" in server._load_resource("gene-resolution-guide.md")
    assert "These examples are not exhaustive" in server._load_resource("gene-resolution-guide.md")
    assert "pedcbioportal.kidsfirstdrc.org" in server._load_resource("study-resolution-guide.md")


def test_new_targeted_guides_stay_concise():
    targeted_guides = [
        server._load_resource("external-resources-guide.md"),
        server._load_resource("gene-resolution-guide.md"),
        server._load_resource("study-resolution-guide.md"),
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
    clinical = server._load_resource("clinical-data-guide.md")
    mutation = server._load_resource("mutation-frequency-guide.md")
    faq = server._load_resource("faq-guide.md")
    pitfalls = server._load_resource("common-pitfalls.md")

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


def test_guides_and_prompt_route_cross_study_questions_to_the_tool():
    prompt = server._load_resource("system-prompt.md")
    stats = server._load_resource("statistical-tests-guide.md")
    mutation = server._load_resource("mutation-frequency-guide.md")
    resolution = server._load_resource("study-resolution-guide.md")
    pitfalls = server._load_resource("common-pitfalls.md")

    for text in (prompt, stats, mutation, resolution, pitfalls):
        assert "cross_study_alteration_frequency" in text

    # Study-vs-study used to be declared uncovered; it is now routed, and the
    # crude cross-study sum is a forbidden shape.
    assert "**Study-vs-study**" in stats
    assert "random-effects" in stats
    assert "a SUM/SUM across studies" in stats
    assert "cohort A vs cohort B inside one study" in stats
    assert "### Across named studies (`cross_study_alteration_frequency`)" in mutation
    assert "never report it as 0%" in mutation
    assert "## Same Cohort, Several Releases" in resolution
    assert "*_tcga_pan_can_atlas_2018" in prompt
    assert "never add counts across studies" in prompt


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
