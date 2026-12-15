from cbioportal_mcp import server


def test_all_numbered_pitfalls_are_parsed():
    sections = server._common_pitfall_sections()

    for number in ["1", "2", "3", "4", "5", "5b", "5c", "6", "7", "8", "9", "10",
                    "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "24", "25",
                    "26"]:
        assert number in sections, f"pitfall #{number} missing from parsed sections"


def test_pitfall_numbers_are_unique():
    numbers = server._PITFALL_HEADER_RE.findall(server._common_pitfalls_guide_text())

    duplicates = sorted({n for n in numbers if numbers.count(n) > 1})
    assert not duplicates, f"pitfall numbers used twice (one section becomes unreachable): {duplicates}"


def test_lettered_pitfalls_are_each_reachable():
    assert "IMPLIED LITERATURE REVIEW" in server.read_guide.fn.__wrapped__("cbioportal://common-pitfalls#17b")
    assert "AMBIGUOUS ACC" in server.read_guide.fn.__wrapped__("cbioportal://common-pitfalls#17c")
    assert "LEFT- VS RIGHT-SIDED" in server.read_guide.fn.__wrapped__("cbioportal://common-pitfalls#17d")


def test_fragment_returns_only_the_requested_pitfall():
    fragment = server.read_guide.fn.__wrapped__("cbioportal://common-pitfalls#16")

    assert "SILENT QUERY SUBSTITUTION" in fragment
    assert "CRITICAL MUTATION FREQUENCY ERRORS" not in fragment
    assert "ENUMERATION / CATALOG QUESTIONS" not in fragment


def test_fragment_is_much_smaller_than_full_guide():
    full_guide = server.read_guide.fn.__wrapped__("cbioportal://common-pitfalls")
    fragment = server.read_guide.fn.__wrapped__("cbioportal://common-pitfalls#16")

    assert len(fragment.split()) < len(full_guide.split()) / 5


def test_unknown_pitfall_number_lists_available_numbers_instead_of_crashing():
    result = server.read_guide.fn.__wrapped__("cbioportal://common-pitfalls#999")

    assert "No pitfall numbered '999'" in result
    assert "16" in result
    assert "cbioportal://common-pitfalls" in result


def test_full_guide_is_unchanged_and_still_readable():
    result = server.read_guide.fn.__wrapped__("cbioportal://common-pitfalls")

    assert "FLAWED PREMISE OR NONEXISTENT DATA FIELD" in result
    assert "SILENT QUERY SUBSTITUTION" in result


def test_system_prompt_routes_pitfall_16_and_21_to_fragment_uris():
    prompt = server._load_resource("system-prompt.md")

    assert "cbioportal://common-pitfalls#16" in prompt
    assert "cbioportal://common-pitfalls#21" in prompt


def test_select_tool_description_points_at_dialect_pitfall():
    description = server.mcp._tool_manager._tools["clickhouse_run_select_query"].description

    assert "UNION ALL" in description
    assert "cbioportal://common-pitfalls#24" in description
    assert "DIALECT" in server.read_guide.fn.__wrapped__("cbioportal://common-pitfalls#24")


def test_ch_studies_pitfall_says_blood_not_tumor():
    fragment = server.read_guide.fn.__wrapped__("cbioportal://common-pitfalls#25")

    assert "msk_ch_2020" in fragment and "msk_ch_2023" in fragment
    assert "blood" in fragment.lower()


def test_hgvs_c_notation_pitfall_searches_by_protein_position():
    fragment = server.read_guide.fn.__wrapped__("cbioportal://common-pitfalls#26")

    assert "HGVS c. NOTATION" in fragment
    assert "ceil(c_position / 3)" in fragment
    assert "proteinPosStart" in fragment
    assert "in-frame" in fragment.lower()


def test_mutation_frequency_guide_points_c_notation_to_pitfall_26():
    guide = server._load_resource("mutation-frequency-guide.md")

    assert "cbioportal://common-pitfalls#26" in guide
