from cbioportal_mcp import server

search = server.search_oncotree.fn.__wrapped__


def test_code_lookup_returns_names_and_hematologic_flag_in_input_order():
    results = search(codes=["PCM", "PHC", "PAST", "LUAD", "AML"])

    assert [r["code"] for r in results] == ["PCM", "PHC", "PAST", "LUAD", "AML"]
    by_code = {r["code"]: r for r in results}
    assert by_code["PCM"]["name"] == "Plasma Cell Myeloma"
    assert by_code["PCM"]["hematologic"] is True
    assert by_code["PHC"]["name"] == "Pheochromocytoma"
    assert by_code["PHC"]["hematologic"] is False
    assert by_code["PAST"]["name"] == "Pilocytic Astrocytoma"
    assert by_code["AML"]["hematologic"] is True
    assert by_code["LUAD"]["hematologic"] is False
    assert all(r["found"] for r in results)


def test_code_lookup_is_case_insensitive_and_deduplicates():
    results = search(codes=["luad", "LUAD", " Luad "])

    assert len(results) == 1
    assert results[0]["code"] == "LUAD"


def test_code_lookup_reports_unknown_and_deprecated_codes():
    results = search(codes=["NOT_A_CODE", "ALL"])

    unknown, deprecated = results
    assert unknown == {"code": "NOT_A_CODE", "found": False}
    assert deprecated["found"] is False
    assert set(deprecated["replacedBy"]) >= {"BLL", "TLL"}


def test_code_lookup_limit():
    results = search(codes=[f"X{i}" for i in range(501)])

    assert "error" in results[0]


def test_search_term_still_required_without_codes():
    assert "error" in search()[0]
    assert search("LUAD")[0]["code"] == "LUAD"
