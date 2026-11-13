import pytest

from jarvis.wiki import front_matter

PAGE = """---
title: "Risk, Uncertainty and Profit"
authors: ["Knight, F. H."]
year: 1921
tags: [knightian-uncertainty, risk]
---

# Risk, Uncertainty and Profit

Body with {"json": "braces"}.
"""


def test_parse_splits_front_matter_from_body():
    front, body = front_matter.parse(PAGE)
    assert front == {
        "title": "Risk, Uncertainty and Profit",
        "authors": ["Knight, F. H."],
        "year": 1921,
        "tags": ["knightian-uncertainty", "risk"],
    }
    assert body == '\n# Risk, Uncertainty and Profit\n\nBody with {"json": "braces"}.\n'


def test_parse_returns_whole_text_without_front_matter():
    assert front_matter.parse("# Title\n\nBody.\n") == ({}, "# Title\n\nBody.\n")


def test_parse_reads_empty_front_matter_as_empty_mapping():
    assert front_matter.parse("---\n\n---\nBody.\n") == ({}, "Body.\n")


@pytest.mark.parametrize(
    "text",
    ["---\n- a\n- b\n---\nBody.\n", "---\nplain\n---\nBody.\n"],
)
def test_a_list_or_scalar_block_gives_empty_front_matter(text):
    assert front_matter.parse(text) == ({}, "Body.\n")


def test_links_returns_distinct_targets_without_labels_or_anchors():
    text = (
        "See [[ambiguity]], [[Knight (1921), Risk|Knight 1921]] and [[ambiguity#Definition]]; "
        'related: ["[[model-uncertainty]]"].'
    )
    assert front_matter.links(text) == ["ambiguity", "Knight (1921), Risk", "model-uncertainty"]
