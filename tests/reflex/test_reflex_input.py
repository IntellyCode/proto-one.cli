import re

from jarvis.memory.embedder import CLASSIFICATION
from jarvis.reflex.embed_window import EmbedWindow
from jarvis.reflex.reflex_input import ReflexInput

WINDOW = EmbedWindow(350)
SENTENCE_END = re.compile(r"(?<=[.?!])\s+")


def harness_previous(previous: str | None) -> str | None:
    return None if previous is None else CLASSIFICATION + " ".join(previous.split()[-60:])


def harness_user(user: str) -> list[str]:
    segments: list[str] = []
    for sentence in SENTENCE_END.split(WINDOW.cut(user).strip()):
        words = sentence.split()
        if len(words) > 40:
            segments += [" ".join(words[i : i + 25]) for i in range(0, len(words), 25)]
        elif words:
            segments.append(sentence)
    if not segments:
        segments = [""]
    if len(segments) > 8:
        segments = segments[:2] + segments[2 - 8 :]
    return [CLASSIFICATION + segment for segment in segments]


def words(count: int, tag: str = "w") -> str:
    return " ".join(f"{tag}{number}" for number in range(count))


def test_a_short_pair_matches_the_harness():
    previous = "Shall I send the draft to the printer shop, sir?"
    text = "Yes, send it. Then close the window."
    result = ReflexInput("Nova", []).segments(previous, text)
    assert result.previous == harness_previous(previous)
    assert result.user == harness_user(text)
    assert result.user == [
        CLASSIFICATION + "Yes, send it.",
        CLASSIFICATION + "Then close the window.",
    ]


def test_a_missing_previous_line_gives_none():
    assert ReflexInput("Nova", []).segments(None, "Hello there.").previous is None


def test_the_previous_line_keeps_its_last_sixty_words():
    previous = words(100, "p")
    result = ReflexInput("Nova", []).segments(previous, "Go on.")
    assert result.previous == harness_previous(previous)
    assert result.previous == CLASSIFICATION + " ".join(f"p{n}" for n in range(40, 100))


def test_a_text_of_400_words_is_windowed_and_split_like_the_harness():
    text = words(400)
    result = ReflexInput("Nova", []).segments(None, text)
    assert result.user == harness_user(text)
    assert len(result.user) == 8


def test_a_text_without_a_final_mark_keeps_its_last_sentence():
    text = "I looked at the plan. It needs another pass and then"
    result = ReflexInput("Nova", []).segments(None, text)
    assert result.user == harness_user(text)
    assert result.user[-1] == CLASSIFICATION + "It needs another pass and then"


def test_a_sentence_of_sixty_words_is_cut_into_chunks_of_twenty_five():
    text = words(60)
    result = ReflexInput("Nova", []).segments(None, text)
    assert result.user == harness_user(text)
    sizes = [len(segment.removeprefix(CLASSIFICATION).split()) for segment in result.user]
    assert sizes == [25, 25, 10]


def test_aliases_become_the_name_in_both_texts_by_whole_word_and_case():
    reader = ReflexInput("Nova", ["Nover", "Nofa"])
    result = reader.segments("Nofa is here, sir. Novation stays.", "nover, open the file.")
    assert result.previous == CLASSIFICATION + "Nova is here, sir. Novation stays."
    assert result.user == [CLASSIFICATION + "Nova, open the file."]


def test_an_empty_text_gives_one_empty_segment():
    assert ReflexInput("Nova", []).segments(None, "").user == [CLASSIFICATION]


def test_a_blank_previous_line_gives_none():
    assert ReflexInput("Nova", []).segments("   ", "Hello there.").previous is None
