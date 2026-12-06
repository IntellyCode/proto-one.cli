from jarvis.brain.speak_call import SpeakCall
from jarvis.brain.speech_line import SpeechLine


def call() -> SpeakCall:
    return SpeakCall(SpeechLine(id="S1", tool_use_id="t-1", status="queued"))


def test_sentences_leave_as_the_text_streams_and_the_closing_fragment_ends_the_paragraph():
    speak = call()
    assert speak.feed('{"text": "One. Tw') == ["One. "]
    assert speak.feed('o. Three') == ["Two. "]
    assert speak.feed('."}') == ["Three.\n\n"]


def test_the_complete_input_returns_what_the_fragments_left():
    speak = call()
    assert speak.feed('{"text": "One. Tw') == ["One. "]
    assert speak.finish({"text": "One. Two."}) == ["Two.\n\n"]


def test_a_call_that_closed_its_text_has_nothing_left_at_its_end():
    speak = call()
    speak.feed('{"text": "Only one."}')
    assert speak.finish({"text": "Only one."}) == []


def test_a_repeat_returns_the_stored_text_ending_in_a_paragraph_break():
    assert call().repeat("Say it. Again. ") == ["Say it. ", "Again.\n\n"]


def test_a_paragraph_inside_the_text_keeps_its_own_break_and_the_call_ends_in_one():
    speak = call()
    units = speak.feed('{"text": "One.\\n\\nTwo."}')
    assert units == ["One.\n\n", "Two.\n\n"]
