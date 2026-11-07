from pathlib import Path

from jarvis.lexicon.lexicon_seed import LexiconSeed

ROOT = Path(__file__).parents[2]


def test_loads_active_seed_terms_with_their_aliases(tmp_path: Path):
    path = tmp_path / "lexicon.yaml"
    path.write_text(
        "- term: Gilboa\n  kind: name\n  aliases: [Jilbo, Bilboa]\n- term: maxmin\n  kind: term\n"
    )
    terms, aliases = LexiconSeed(path).load()
    assert [(t.term, t.kind, t.source, t.state) for t in terms] == [
        ("Gilboa", "name", "seed", "active"),
        ("maxmin", "term", "seed", "active"),
    ]
    assert [(a.alias, a.term_id, a.state) for a in aliases] == [
        ("Jilbo", terms[0].term_id, "active"),
        ("Bilboa", terms[0].term_id, "active"),
    ]
    assert all(a.accepted_ts is not None for a in aliases)


def test_the_repository_seed_file_loads():
    terms, aliases = LexiconSeed(ROOT / "config" / "lexicon.yaml").load()
    spellings = [term.term for term in terms]
    assert "Jarvis" in spellings
    assert not {"Denis", "Zenios", "Denis Zenios"} & set(spellings)
    assert {alias.term_id for alias in aliases} <= {term.term_id for term in terms}
