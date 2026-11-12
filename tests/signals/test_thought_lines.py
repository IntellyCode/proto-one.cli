from jarvis.contracts import Thought
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.signals.thought_lines import background_thought, second_thought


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
