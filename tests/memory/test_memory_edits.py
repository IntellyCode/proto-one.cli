from jarvis.memory.memory_edits import MemoryEdits

TEXT = "# M\n\n## Facts\n- a\n- b\n\n## Recent\nnone\n\n## Last\n- z\n"


def apply(block: str, text: str = TEXT) -> str:
    return MemoryEdits.apply(text, block, "MEMORY.md")


def test_a_block_of_edits_opens_with_a_marker():
    assert MemoryEdits.holds("--- delete\n- a\n")
    assert not MemoryEdits.holds("---\nname: x\n---\n")
    assert not MemoryEdits.holds("# Skill\n--- delete\n")


def test_replace_swaps_exact_text_once():
    assert apply("--- replace\n- a\n+++\n- c\n").count("- c") == 1
    assert "- a\n" not in apply("--- replace\n- a\n+++\n- c\n")


def test_replace_of_text_that_occurs_twice_or_never_is_skipped():
    twice = "x\nx\n"
    assert apply("--- replace\nx\n+++\ny\n", twice) == twice
    assert apply("--- replace\nq\n+++\ny\n") == TEXT
    assert apply("--- replace\n- a\n") == TEXT


def test_append_adds_to_the_end_of_the_named_section():
    assert apply("--- append ## Facts\n- c\n") == TEXT.replace("- b\n", "- b\n- c\n")


def test_append_replaces_the_none_placeholder():
    assert apply("--- append ## Recent\n- 2026-11-27 x\n") == TEXT.replace("none", "- 2026-11-27 x")


def test_append_to_the_last_section_and_to_an_absent_one():
    assert apply("--- append ## Last\n- y\n").endswith("- z\n- y\n")
    assert apply("--- append ## Missing\n- y\n") == TEXT


def test_delete_removes_its_line():
    assert apply("--- delete\n- a\n") == TEXT.replace("- a\n", "")


def test_section_replaces_the_whole_section():
    result = apply("--- section ## Facts\n## Facts\n- new\n")
    assert result == TEXT.replace("- a\n- b\n", "- new\n")


def test_a_section_body_without_its_heading_line_gets_it():
    assert apply("--- section ## Facts\n- new\n") == TEXT.replace("- a\n- b\n", "- new\n")


def test_operations_apply_in_order_and_a_skipped_one_leaves_the_others():
    block = "--- replace\nabsent\n+++\nx\n--- delete\n- b\n--- append ## Facts\n- c\n"
    assert apply(block) == TEXT.replace("- b\n", "- c\n")
