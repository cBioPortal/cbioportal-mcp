from cbioportal_mcp import server


def test_system_prompt_asks_for_current_oncotree_code_in_answers():
    prompt = server._load_resource("system-prompt.md")

    assert "Write the current code in the answer." in prompt
    assert "When `search_oncotree` returns `replacedCodes`" in prompt
    assert "Keep study IDs, links and raw clinical values unchanged." in prompt
    assert "GBM was replaced by GB (Glioblastoma, IDH-Wildtype)" in prompt
    assert "IDH-wildtype by definition" in prompt


def test_prompt_example_matches_oncotree_data():
    entry = next(e for e in server._load_oncotree_data() if e["code"] == "GB")

    assert entry["name"] == "Glioblastoma, IDH-Wildtype"
    assert "GBM" in entry.get("revocations", [])
