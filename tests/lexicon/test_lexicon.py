import os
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
    entries = LexiconFile(folder / "lexicon.yaml").read().entries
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
    [entry] = LexiconFile(folder / "lexicon.yaml").read().entries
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


OWN = "# my supervisor\n  - term: Zonar   # the lab\n    aliases: [sonar bell]\n\n# the rest\n"


async def test_a_correction_is_added_under_what_he_wrote(lexicon: Lexicon, folder: Path):
    folder.mkdir()
    (folder / "lexicon.yaml").write_text(OWN)
    await lexicon.start()
    await lexicon.correct_now("quorble", "Quarbel")
    await lexicon.correct_now("nigh tian", "zonar")
    assert (folder / "lexicon.yaml").read_text() == OWN + (
        "  - term: Quarbel\n    aliases:\n    - quorble\n"
        "  - term: Zonar\n    aliases:\n    - nigh tian\n"
    )
    assert heard(lexicon, "sonar bell, quorble, nigh tian") == "Zonar, Quarbel, Zonar"


async def test_a_new_file_says_who_writes_it(lexicon: Lexicon, folder: Path):
    await lexicon.start()
    await lexicon.correct_now("quorble", "Quarbel")
    first, second = (folder / "lexicon.yaml").read_text().splitlines()[:2]
    assert first.startswith("# ") and second == "- term: Quarbel"


@pytest.mark.parametrize(
    ("entries", "reads"),
    [
        ("- term: Zonar\n  blocked: [quorble]\n- term: Zonar\n  aliases: [quorble]\n", "Zonar"),
        ("- term: Zonar\n  aliases: [quorble]\n- term: Zonar\n  blocked: [quorble]\n", "quorble"),
        ("- term: Zonar\n  aliases: [quorble]\n  blocked: [quorble]\n", "quorble"),
        ("- term: Zonar\n  aliases: [quorble]\n- term: Quillon\n  aliases: [quorble]\n", "Quillon"),
    ],
)
async def test_the_later_entry_wins_a_spelling(
    lexicon: Lexicon, folder: Path, entries: str, reads: str
):
    folder.mkdir()
    (folder / "lexicon.yaml").write_text(entries)
    await lexicon.start()
    assert heard(lexicon, "quorble") == reads


@pytest.mark.parametrize(
    "wrong",
    [
        "- term: 1984",
        "- Zonar",
        "- term: Zonar\n  alias: [sonar]",
        "- term: Zonar\n  aliases: sonar",
        "- term: On",
    ],
)
async def test_a_wrong_entry_is_left_out_and_named(lexicon: Lexicon, folder: Path, wrong: str):
    folder.mkdir()
    (folder / "lexicon.yaml").write_text(f"- term: Zorbian\n  aliases: [quorble]\n{wrong}\n")
    await lexicon.start()
    [fault] = lexicon.faults
    assert f"{folder / 'lexicon.yaml'} line 3" in fault
    assert heard(lexicon, "quorble") == "Zorbian"


@pytest.mark.parametrize("text", ["- term: [\n", "term: Zonar\n", "[{term: Zonar}]\n"])
async def test_a_file_no_entry_can_be_added_to_stays_as_it_is(
    lexicon: Lexicon, folder: Path, text: str
):
    folder.mkdir()
    (folder / "lexicon.yaml").write_text(text)
    await lexicon.start()
    assert heard(lexicon, "Hey Javis") == "Hey Jarvis"
    line = await lexicon.correct_now("quorble", "Quarbel")
    assert line.startswith("Not saved: ") and str(folder / "lexicon.yaml") in line
    await lexicon.add_name("Alex")
    assert (folder / "lexicon.yaml").read_text() == text


async def test_a_protected_spelling_matches_his_term_in_any_case(lexicon: Lexicon, folder: Path):
    folder.mkdir()
    (folder / "lexicon.yaml").write_text("- term: Mukherjee\n  aliases: [Mukkers]\n")
    (folder / "lexicon_known.txt").write_text("mukherjee\n")
    await lexicon.start()
    assert heard(lexicon, "ask Mukkers") == "ask Mukherjee"


async def test_a_correction_is_on_the_disk_when_it_is_said(
    lexicon: Lexicon, monkeypatch: pytest.MonkeyPatch
):
    await lexicon.start()
    synced = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (synced.append(fd), real(fd)))
    await lexicon.correct_now("quorble", "Quarbel")
    assert synced


async def test_two_terms_that_differ_in_a_number_keep_their_own_spoken_forms(
    lexicon: Lexicon, folder: Path
):
    folder.mkdir()
    (folder / "lexicon.yaml").write_text(
        "- term: GPT-4\n  aliases: [gibbity four]\n- term: GPT-5\n  aliases: [gibbity five]\n"
    )
    await lexicon.start()
    assert heard(lexicon, "gibbity four") == "GPT-4"
    assert heard(lexicon, "gibbity five") == "GPT-5"
    assert heard(lexicon, "gpt is down") == "gpt is down"


async def test_a_new_spoken_form_reads_as_the_term_he_named(lexicon: Lexicon, folder: Path):
    folder.mkdir()
    (folder / "lexicon.yaml").write_text("- term: GPT-5\n")
    await lexicon.start()
    assert "reads as GPT-4" in await lexicon.correct_now("gibbity four", "GPT-4")
    assert heard(lexicon, "gibbity four") == "GPT-4"


async def test_a_misheard_word_of_two_numbered_terms_reads_as_the_later_one(
    lexicon: Lexicon, folder: Path
):
    folder.mkdir()
    (folder / "lexicon.yaml").write_text("- term: Quarbel 3\n- term: Quarbel 4\n")
    await lexicon.start()
    assert heard(lexicon, "ask Quarble") == "ask Quarbel 4"
    assert heard(lexicon, "ask Quarbel") == "ask Quarbel"
