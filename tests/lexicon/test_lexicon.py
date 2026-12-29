from pathlib import Path

import pytest

from jarvis.config.lexicon_config import LexiconConfig
from jarvis.lexicon import Lexicon
from jarvis.lexicon.lexicon_file import LexiconFile
from jarvis.lexicon.ordinary_words import OrdinaryWords
from tests.lexicon.samples import final


@pytest.fixture
def lexicon(folder: Path, lexicon_config: LexiconConfig, ordinary: OrdinaryWords) -> Lexicon:
    return Lexicon(folder, lexicon_config, ordinary)


def heard(lexicon: Lexicon, text: str) -> str:
    return lexicon.matcher.correct(final(text)).text


async def test_start_loads_the_shipped_file(lexicon: Lexicon, folder: Path):
    await lexicon.start()
    corrected = lexicon.matcher.correct(final("Hey Javis, ask Jarba about maxmin."))
    assert corrected.text == "Hey Jarvis, ask Jarvis about maxmin."
    assert [c.method for c in corrected.corrections] == ["fuzzy", "alias"]
    assert heard(lexicon, "Jervis") == "Jarvis"
    assert heard(lexicon, "Jarvik") == "Jarvik"
    assert not folder.exists()


@pytest.mark.parametrize(
    ("owner", "names"),
    [("Alex", ["Alex"]), ("Jordan Moreau", ["Jordan Moreau", "Jordan", "Moreau"])],
)
async def test_the_owner_name_and_its_words_become_his_terms(
    lexicon: Lexicon, folder: Path, owner: str, names: list[str]
):
    await lexicon.start()
    await lexicon.add_name(owner)
    await lexicon.add_name(owner)
    entries = LexiconFile(folder / "lexicon.yaml").read()
    assert [(e.term, e.kind) for e in entries] == [(name, "name") for name in names]
    assert heard(lexicon, f"This is {owner.replace('i', 'y', 1)}.") == f"This is {owner}."


async def test_his_entry_wins_over_the_shipped_one(lexicon: Lexicon, folder: Path):
    folder.mkdir()
    (folder / "lexicon.yaml").write_text(
        "- term: JARVIS\n- term: Zorbian\n  aliases: [Jarba]\n  blocked:\n"
    )
    await lexicon.start()
    assert heard(lexicon, "Hey Javis") == "Hey JARVIS"
    assert heard(lexicon, "Jarba") == "Zorbian"


async def test_a_known_spelling_stays_and_is_no_target(lexicon: Lexicon, folder: Path):
    folder.mkdir()
    (folder / "lexicon.yaml").write_text("- term: Mukherjee\n  aliases: [Mukkers]\n")
    (folder / "lexicon_known.txt").write_text("Mukherjee\nMukarji\n")
    await lexicon.start()
    assert heard(lexicon, "Mukarji") == "Mukarji"
    assert heard(lexicon, "Mukherji") == "Mukerji"
    assert heard(lexicon, "Mukkers") == "Mukherjee"


async def test_a_correction_is_written_and_holds_after_a_restart(
    lexicon: Lexicon, folder: Path, lexicon_config: LexiconConfig, ordinary: OrdinaryWords
):
    await lexicon.start()
    line = await lexicon.correct_now("nigh tian", "Zorbian")
    assert line.startswith("Saved: nigh tian now reads as Zorbian.")
    assert heard(lexicon, "a nigh tian risk") == "a Zorbian risk"
    await lexicon.correct_now("nigh tian", "Zorbian")
    again = Lexicon(folder, lexicon_config, ordinary)
    await again.start()
    assert heard(again, "a nigh tian risk") == "a Zorbian risk"
    [entry] = LexiconFile(folder / "lexicon.yaml").read()
    assert (entry.term, entry.aliases) == ("Zorbian", ["nigh tian"])


async def test_the_latest_correction_of_a_word_wins(lexicon: Lexicon, folder: Path):
    await lexicon.start()
    await lexicon.correct_now("nigh tian", "Zorbian")
    await lexicon.correct_now("nigh tian", "Quillon")
    assert heard(lexicon, "nigh tian") == "Quillon"


@pytest.mark.parametrize(
    ("word", "reason"), [("the", "an ordinary word"), ("Ellsberg", "a stored term")]
)
async def test_correct_now_keeps_the_word_as_heard(lexicon: Lexicon, word: str, reason: str):
    await lexicon.start()
    line = await lexicon.correct_now(word, "Zorbian")
    assert line.startswith(f"{word} is {reason}; it stays as heard.")
    assert heard(lexicon, f"{word} risk") == f"{word} risk"


async def test_a_broken_file_stops_the_start_naming_it(lexicon: Lexicon, folder: Path):
    folder.mkdir()
    (folder / "lexicon.yaml").write_text("term: [")
    with pytest.raises(ValueError, match="lexicon.yaml"):
        await lexicon.start()
