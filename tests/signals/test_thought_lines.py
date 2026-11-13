from jarvis.contracts import Thought
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.signals.thought_lines import (
    background_thought,
    owner_words,
    second_thought,
    speech_cut,
)


def _thought(level: str, text: str, grounds: str | None = None) -> Thought:
    return Thought(
        thought_id="R1",
        conversation_id="C1",
        level=level,
        text=text,
        grounds=grounds,
        as_of_turn_id="T3",
        fate="queued",
        created_ts=0.0,
    )


def test_a_second_thought_renders_with_its_grounds_in_brackets():
    thought = _thought("second", "The meeting moved to Thursday", "the calendar entry")
    assert SignalRenderer().render([second_thought(thought)]) == (
        "[Second thought]: The meeting moved to Thursday (from the calendar entry)."
    )


def test_two_background_thoughts_join_oldest_first_into_one_line():
    thoughts = [
        _thought("background", "Maya sounded tired."),
        _thought("background", "She mentioned a deadline."),
    ]
    assert SignalRenderer().render([background_thought(thoughts)]) == (
        "[Background thought]: Maya sounded tired. She mentioned a deadline."
    )


def test_the_owner_words_render_as_the_owner_person_line():
    assert SignalRenderer().render([owner_words("Maya", "hold on")]) == "[Person: Maya]: hold on"


def test_speech_cut_names_the_sentence_and_the_heard_words():
    assert SignalRenderer().render([speech_cut("we meet at seven tonight", "we meet at")]) == (
        '[Context]: Your speech stopped at this thought, in the sentence "we meet at seven '
        'tonight", after the words "we meet at"; the rest of that answer went unheard.'
    )


def test_speech_cut_before_the_first_word():
    assert SignalRenderer().render([speech_cut("we meet at seven tonight", "")]) == (
        '[Context]: Your speech stopped at this thought, just before the sentence "we meet at '
        'seven tonight"; that sentence and the rest of that answer went unheard.'
    )


def test_speech_cut_at_the_end_of_a_sentence():
    assert SignalRenderer().render([speech_cut(None, "")]) == (
        "[Context]: Your speech stopped at this thought, at the end of a sentence; the rest "
        "of that answer went unheard."
    )
