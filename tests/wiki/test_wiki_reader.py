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

PDF = b"%PDF-1.4\n%\xe2\xe3\n"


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
    (tmp_path / "outside.md").write_text("outside the folder\n")
    (root / "AmbiguityWiki" / "wiki" / "escape.md").symlink_to(tmp_path / "outside.md")
    return root


@pytest.fixture
def reader(wiki: Path) -> WikiReader:
    return WikiReader(wiki, lambda: ["AmbiguityWiki", "PoliticalRiskWiki"])


@pytest.fixture
def modes(monkeypatch) -> list[str]:
    recorded = []

    def spy(file, mode="r", *args, **kwargs):
        recorded.append(mode)
        return builtins.open(file, mode, *args, **kwargs)

    monkeypatch.setattr(wiki_reader, "open", spy, raising=False)
    return recorded


def test_pages_lists_markdown_of_the_wikis_outside_hidden_directories(reader):
    assert reader.pages() == [
        "AmbiguityWiki/Ambiguity Wiki.md",
        "AmbiguityWiki/wiki/concepts/knightian-uncertainty.md",
        "AmbiguityWiki/wiki/escape.md",
        "AmbiguityWiki/wiki/sources/knight.md",
        "PoliticalRiskWiki/wiki/log.md",
    ]


def test_no_wikis_give_no_pages(wiki: Path):
    assert WikiReader(wiki, lambda: []).pages() == []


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


def test_a_document_outside_every_wiki_reads_with_an_empty_section(reader):
    page = reader.read("PrivateWiki/secret.md")
    assert (page.section, page.level) == ("", "other")


def test_a_wiki_at_depth_lists_and_reads_its_pages(wiki: Path):
    path = "Team/Research/DeepWiki/wiki/sources/deep.md"
    (wiki / path).parent.mkdir(parents=True)
    (wiki / path).write_text(SOURCE)
    deep = WikiReader(wiki, lambda: ["Team/Research/DeepWiki"])
    assert deep.pages() == [path]
    page = deep.read(path)
    assert (page.section, page.level) == ("Team/Research/DeepWiki", "source")


def test_the_wiki_list_is_read_at_each_call(wiki: Path):
    wikis = ["AmbiguityWiki"]
    reader = WikiReader(wiki, lambda: wikis)
    assert "PoliticalRiskWiki/wiki/log.md" not in reader.pages()
    wikis.append("PoliticalRiskWiki")
    assert "PoliticalRiskWiki/wiki/log.md" in reader.pages()


def test_digest_is_the_sha256_of_the_file_bytes(reader, wiki):
    path = "AmbiguityWiki/wiki/sources/knight.md"
    assert reader.digest(path) == hashlib.sha256((wiki / path).read_bytes()).hexdigest()


@pytest.mark.parametrize(
    "path",
    [
        "../outside.md",
        "AmbiguityWiki/wiki/escape.md",
        "AmbiguityWiki/../../outside.md",
    ],
)
def test_read_and_digest_refuse_paths_outside_the_root(reader, path):
    with pytest.raises(ValueError):
        reader.read(path)
    with pytest.raises(ValueError):
        reader.digest(path)


def test_files_open_with_mode_r_only(reader, modes):
    reader.read("AmbiguityWiki/wiki/sources/knight.md")
    reader.digest("AmbiguityWiki/wiki/concepts/knightian-uncertainty.md")
    assert modes == ["r", "r"]


def test_a_pdf_reads_with_empty_text_and_the_digest_of_its_bytes(wiki: Path, modes):
    path = "PoliticalRiskWiki/wiki/article.pdf"
    (wiki / path).write_bytes(PDF)
    page = WikiReader(wiki, lambda: ["PoliticalRiskWiki"]).read(path)
    assert page.text == ""
    assert page.sha256 == hashlib.sha256(PDF).hexdigest()
    assert modes == ["rb"]


def test_a_file_past_the_guard_reads_its_head(wiki: Path, monkeypatch):
    monkeypatch.setattr(wiki_reader, "READ_GUARD", 10)
    path = "AmbiguityWiki/wiki/sources/head.md"
    text = "abcdefghij" * 3
    (wiki / path).write_text(text)
    page = WikiReader(wiki, lambda: ["AmbiguityWiki"]).read(path)
    assert page.text == text[:10]
    assert page.sha256 == hashlib.sha256(text[:10].encode()).hexdigest()


def test_a_binary_file_reads_without_raising(reader, wiki):
    path = "PrivateWiki/data.bin"
    (wiki / path).write_bytes(bytes(range(256)))
    page = reader.read(path)
    assert len(page.text) <= 256
