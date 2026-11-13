import builtins
import hashlib
from pathlib import Path

import pytest

from jarvis.wiki import WikiReader, wiki_reader

SOURCE = """---
title: "Risk, Uncertainty and Profit"
authors: ["Knight, F. H."]
year: 1921
tags: [knightian-uncertainty, risk]
---

# Risk, Uncertainty and Profit

Defines [[knightian-uncertainty]].
"""

CONCEPT = """---
concept: "Knightian Uncertainty"
related_concepts: ["[[ambiguity]]"]
---

# Knightian Uncertainty

From [[Knight (1921), Risk|Knight 1921]].
"""


@pytest.fixture
def wiki(tmp_path: Path) -> Path:
    root = tmp_path / "wiki"
    for path, text in {
        "AmbiguityWiki/wiki/sources/knight.md": SOURCE,
        "AmbiguityWiki/wiki/concepts/knightian-uncertainty.md": CONCEPT,
        "AmbiguityWiki/Ambiguity Wiki.md": "# Ambiguity Wiki\n",
        "AmbiguityWiki/.obsidian/workspace.md": "hidden\n",
        "PoliticalRiskWiki/wiki/log.md": "# Log\n",
        "PrivateWiki/secret.md": "outside the sections\n",
    }.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    (root / "AmbiguityWiki" / "wiki" / "escape.md").symlink_to(root / "PrivateWiki" / "secret.md")
    return root


@pytest.fixture
def reader(wiki: Path) -> WikiReader:
    return WikiReader(wiki, ["AmbiguityWiki", "PoliticalRiskWiki"])


def test_pages_lists_markdown_of_the_sections_outside_hidden_directories(reader):
    assert reader.pages() == [
        "AmbiguityWiki/Ambiguity Wiki.md",
        "AmbiguityWiki/wiki/concepts/knightian-uncertainty.md",
        "AmbiguityWiki/wiki/escape.md",
        "AmbiguityWiki/wiki/sources/knight.md",
        "PoliticalRiskWiki/wiki/log.md",
    ]


def test_no_sections_give_no_pages(wiki: Path):
    assert WikiReader(wiki, []).pages() == []


def test_read_parses_a_source_page(reader):
    page = reader.read("AmbiguityWiki/wiki/sources/knight.md")
    assert (page.section, page.level, page.title) == (
        "AmbiguityWiki",
        "source",
        "Risk, Uncertainty and Profit",
    )
    assert (page.authors, page.year, page.tags) == (
        ["Knight, F. H."],
        1921,
        ["knightian-uncertainty", "risk"],
    )
    assert page.links == ["knightian-uncertainty"]
    assert page.text.startswith("\n# Risk, Uncertainty and Profit")
    assert page.sha256 == hashlib.sha256(SOURCE.encode()).hexdigest()


def test_read_classifies_a_concept_page(reader):
    page = reader.read("AmbiguityWiki/wiki/concepts/knightian-uncertainty.md")
    assert (page.level, page.title, page.authors, page.year, page.tags) == (
        "concept",
        "Knightian Uncertainty",
        [],
        None,
        [],
    )
    assert page.links == ["ambiguity", "Knight (1921), Risk"]


def test_read_classifies_other_pages(reader):
    page = reader.read("PoliticalRiskWiki/wiki/log.md")
    assert (page.section, page.level, page.title) == ("PoliticalRiskWiki", "other", "log")


def test_digest_is_the_sha256_of_the_file_bytes(reader, wiki):
    path = "AmbiguityWiki/wiki/sources/knight.md"
    assert reader.digest(path) == hashlib.sha256((wiki / path).read_bytes()).hexdigest()


@pytest.mark.parametrize(
    "path",
    [
        "AmbiguityWiki/../PrivateWiki/secret.md",
        "../wiki/PrivateWiki/secret.md",
        "PrivateWiki/secret.md",
        "AmbiguityWiki/wiki/escape.md",
    ],
)
def test_read_and_digest_refuse_paths_outside_the_sections(reader, path):
    with pytest.raises(ValueError):
        reader.read(path)
    with pytest.raises(ValueError):
        reader.digest(path)


def test_files_open_with_mode_r_only(reader, monkeypatch):
    modes = []

    def spy(file, mode="r", *args, **kwargs):
        modes.append(mode)
        return builtins.open(file, mode, *args, **kwargs)

    monkeypatch.setattr(wiki_reader, "open", spy, raising=False)
    reader.read("AmbiguityWiki/wiki/sources/knight.md")
    reader.digest("AmbiguityWiki/wiki/concepts/knightian-uncertainty.md")
    assert modes == ["r", "r"]
