from pathlib import Path

from jarvis.lexicon.lexicon_file import LexiconEntry, LexiconFile

ROOT = Path(__file__).parents[2]


def test_written_entries_read_back(tmp_path: Path):
    file = LexiconFile(tmp_path / "data" / "lexicon.yaml")
    entries = [
        LexiconEntry(term="Gilboa", kind="name", aliases=["Jilbo"], blocked=["Jarvik"]),
        LexiconEntry(term="maxmin"),
    ]
    file.write(entries)
    assert file.read() == entries


def test_the_shipped_file_loads():
    entries = LexiconFile(ROOT / "config" / "lexicon.yaml").read()
    spellings = [entry.term for entry in entries]
    assert "Jarvis" in spellings
    assert not {"Alex", "Moreau", "Alex Moreau"} & set(spellings)
    [jarvis] = [entry for entry in entries if entry.term == "Jarvis"]
    assert {"Jarvik", "Jarvison"} <= set(jarvis.blocked)
