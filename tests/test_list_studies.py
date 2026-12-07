from cbioportal_mcp import server


def test_list_studies_adds_clickable_study_urls(monkeypatch):
    monkeypatch.delenv("CBIOPORTAL_MCP_PORTAL_URL", raising=False)
    server._clear_studies_cache()
    monkeypatch.setattr(server, "_list_available_study_guides", lambda: ["brca_test_2026"])
    monkeypatch.setattr(
        server,
        "run_select_query",
        lambda query, query_label=None: [
            {
                "cancer_study_identifier": "brca_test_2026",
                "name": "Breast Test Study",
                "description": "Test study",
                "type_of_cancer_id": "brca",
                "sample_count": 42,
            }
        ],
    )

    studies = server.list_studies.fn.__wrapped__(search="breast", limit=20)

    assert studies == [
        {
            "cancer_study_identifier": "brca_test_2026",
            "name": "Breast Test Study",
            "type_of_cancer_id": "brca",
            "sample_count": 42,
            "has_guide": True,
            "url": "https://www.cbioportal.org/study/summary?id=brca_test_2026",
        }
    ]


def test_prompt_and_faq_reference_study_summary_links(monkeypatch):
    monkeypatch.delenv("CBIOPORTAL_MCP_PORTAL_URL", raising=False)
    prompt = server._load_resource("system-prompt.md")
    faq = server._faq_guide_text()

    assert "When an answer lists studies" in prompt
    assert "https://www.cbioportal.org/study/summary?id=<study_id>" in prompt
    assert "https://www.cbioportal.org/study/summary?id={study_id}" in faq


def test_study_links_follow_the_configured_portal(monkeypatch):
    portal = "https://portal.example.org/cbioportal"
    monkeypatch.setenv("CBIOPORTAL_MCP_PORTAL_URL", portal + "/")
    monkeypatch.setenv("CBIOPORTAL_MCP_PORTAL_API_URL", "http://cbioportal:8080/cbioportal")

    assert server._study_summary_url("brca_x") == portal + "/study/summary?id=brca_x"
    for text in (server._load_resource("system-prompt.md"), server._faq_guide_text()):
        assert portal + "/study/summary?id=" in text
        assert "www.cbioportal.org" not in text
        assert "__PORTAL_URL__" not in text
