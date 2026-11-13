from pathlib import Path

import pytest
from loguru import logger

from jarvis.heartbeat.wiki_topics import WikiTopics
from tests.fakes.fake_embedder import FakeEmbedder

MEASUREMENT = "Alpha/wiki/sources/index.md"
SURVEY = "Alpha/wiki/sources/survey.md"
UNCATEGORISED = "Alpha/wiki/sources/uncategorised.md"
NEW = "Alpha/wiki/sources/new.md"
OUTSIDE = "Beta/wiki/sources/other.md"
TAXONOMY = (
    "---\n"
    "type: meta\n"
    "categories:\n"
    '  - name: "Books and Reviews"\n'
    '  - name: "Measurement"\n'
    "---\n\n"
    "**Books and Reviews** — survey and book-length synthesis.\n"
    "**Measurement** — constructing an index of ambiguity.\n"
)


@pytest.fixture
def wiki(tmp_path: Path) -> Path:
    root = tmp_path / "wiki"
    pages = {
        "Alpha/wiki/categories.md": TAXONOMY,
        MEASUREMENT: '---\ntitle: "Index"\ncategory: "Measurement"\n---\n\n# Index\n',
        SURVEY: '---\ntitle: "Survey"\ncategory: "Books and Reviews"\n---\n\n# Survey\n',
        UNCATEGORISED: (
            '---\ntitle: "Unlabelled"\n---\n\n# Unlabelled\n\n' + "measurement " * 40 + "\n"
        ),
        NEW: '---\ntitle: "New"\ncategory: "Brand New"\n---\n\n# New\n',
        "Beta/wiki/sources/other.md": "# Other\n",
    }
    for page, text in pages.items():
        (root / page).parent.mkdir(parents=True, exist_ok=True)
        (root / page).write_text(text)
    return root


def topics(wiki: Path, wikis: list[str] | None = None) -> WikiTopics:
    return WikiTopics(wiki, lambda: wikis or ["Alpha"], FakeEmbedder(), 0.8)


async def test_a_declared_category_is_the_topic(wiki: Path):
    assert await topics(wiki).topic_for(MEASUREMENT) == "Measurement"
    assert await topics(wiki).topic_for(SURVEY) == "Books and Reviews"


async def test_a_page_without_a_category_takes_the_nearest_one(wiki: Path):
    assert await topics(wiki).topic_for(UNCATEGORISED) == "Measurement"


async def test_a_new_category_is_its_own_topic(wiki: Path):
    assert await topics(wiki).topic_for(NEW) == "Brand New"


async def test_a_page_outside_every_wiki_has_no_topic(wiki: Path):
    assert await topics(wiki).topic_for(OUTSIDE) is None


async def test_a_wiki_at_depth_takes_its_own_categories(wiki: Path):
    taxonomy = wiki / "Team/DeepWiki/wiki/categories.md"
    taxonomy.parent.mkdir(parents=True)
    taxonomy.write_text(TAXONOMY)
    page = wiki / "Team/DeepWiki/wiki/sources/unlabelled.md"
    page.parent.mkdir(parents=True)
    page.write_text('---\ntitle: "Depth"\n---\n\n# Depth\n\n' + "measurement " * 40 + "\n")
    topic = await topics(wiki, ["Team/DeepWiki"]).topic_for(
        "Team/DeepWiki/wiki/sources/unlabelled.md"
    )
    assert topic == "Measurement"


async def test_a_prediction_without_a_page_takes_the_nearest_category(wiki: Path):
    assert await topics(wiki).resolve("measurement " * 40, "H-1") == "Measurement"


@pytest.mark.parametrize(
    "text",
    [
        "---\ntitle: [unclosed\n---\n\n# Bad\n",
        b"---\ntitle: \xff\n---\n\n# Bad\n",
    ],
)
async def test_an_unreadable_page_has_no_topic(wiki: Path, text):
    path = wiki / "Alpha" / "wiki" / "sources" / "bad.md"
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text)
    warnings = []
    sink = logger.add(warnings.append, level="WARNING")
    topic = await topics(wiki).topic_for("Alpha/wiki/sources/bad.md")
    logger.remove(sink)
    assert topic is None
    assert any("bad.md" in warning for warning in warnings)


async def test_a_wiki_without_a_taxonomy_clusters_pages_by_embedding(wiki: Path):
    taxonomy = wiki / "Alpha/wiki/categories.md"
    taxonomy.unlink()
    (wiki / "Alpha/wiki/sources/one.md").write_text(
        '---\ntitle: "Shared"\n---\n\n# same words here\n'
    )
    (wiki / "Alpha/wiki/sources/two.md").write_text(
        '---\ntitle: "Shared"\n---\n\n# same words here\n'
    )
    (wiki / "Alpha/wiki/sources/three.md").write_text("# entirely different text\n")
    mapper = topics(wiki)
    one = await mapper.topic_for("Alpha/wiki/sources/one.md")
    two = await mapper.topic_for("Alpha/wiki/sources/two.md")
    three = await mapper.topic_for("Alpha/wiki/sources/three.md")
    assert one == "Shared"
    assert two == one
    assert three == "three"
