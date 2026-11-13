from pathlib import Path

from jarvis.lexicon.wiki_harvest import WikiHarvest
from jarvis.memory import MemoryStore
from jarvis.wiki import WikiReader
from tests.lexicon.samples import page, term


def write_wiki(wiki_dir: Path):
    concept = 'concept: "Knightian Uncertainty"'
    page(wiki_dir, "Wiki/wiki/concepts/knightian-uncertainty.md", concept)
    page(
        wiki_dir,
        "Wiki/wiki/sources/Gilboa (1989), Maxmin.md",
        'title: "Maxmin expected utility"\n'
        'authors: ["Gilboa, I.", "David Schmeidler"]\n'
        "tags: [knightian-uncertainty, maxmin, ambiguity-aversion]",
    )


async def test_stores_titles_surnames_and_tags_as_known_terms(
    store: MemoryStore, reader: WikiReader, wiki_dir: Path
):
    write_wiki(wiki_dir)
    await WikiHarvest(reader, store).run()
    terms = await store.lexicon.terms("shared", ["known", "active"])
    assert sorted((t.term, t.kind, t.source, t.state) for t in terms) == [
        ("Gilboa", "name", "wiki", "known"),
        ("Knightian Uncertainty", "phrase", "wiki", "known"),
        ("Schmeidler", "name", "wiki", "known"),
        ("ambiguity aversion", "phrase", "wiki", "known"),
        ("maxmin", "term", "wiki", "known"),
    ]
    revisions = await store.database.run(
        lambda connection: connection.execute(
            "SELECT op, author FROM lexicon_revisions"
        ).fetchall()
    )
    assert [tuple(row) for row in revisions] == [("add_term", "harvest")] * 5


async def test_a_blank_author_gives_no_surname(
    store: MemoryStore, reader: WikiReader, wiki_dir: Path
):
    page(
        wiki_dir,
        "Wiki/wiki/sources/blank.md",
        'title: "Blank"\nauthors: ["", "Knight, F. H."]\ntags: []',
    )
    await WikiHarvest(reader, store).run()
    terms = await store.lexicon.terms("shared", ["known", "active"])
    assert [term.term for term in terms] == ["Knight"]


async def test_stored_spellings_stay_as_stored(
    store: MemoryStore, reader: WikiReader, wiki_dir: Path
):
    write_wiki(wiki_dir)
    await store.lexicon.upsert_term(term("Gilboa"))
    harvest = WikiHarvest(reader, store)
    await harvest.run()
    await harvest.run()
    terms = await store.lexicon.terms("shared", ["known", "active"])
    assert len(terms) == 5
    assert [t for t in terms if t.term == "Gilboa"] == [term("Gilboa")]
