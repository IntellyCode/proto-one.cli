from typing import get_args

from jarvis.contracts import SignalLine, SignalTag
from jarvis.signals.signal_parser import SignalParser
from jarvis.signals.signal_renderer import SignalRenderer

LABELS = {"Person": "Alex", "Guest": "2", "Approval": "A-7", "Session": "s1-60", "Agent": "tea"}


def test_every_tag_round_trips_through_renderer_and_parser():
    for tag in get_args(SignalTag):
        line = SignalLine(tag=tag, label=LABELS.get(tag), text=f"A line under {tag}.")
        assert SignalParser().parse(SignalRenderer().render([line])) == [line], tag


def test_a_mixed_history_with_multi_line_text_round_trips():
    lines = [
        SignalLine(tag=tag, label=LABELS.get(tag), text=f"{tag} first.\nAnd {tag} second.")
        for tag in get_args(SignalTag)
    ]
    assert SignalParser().parse(SignalRenderer().render(lines)) == lines


def test_rows_without_a_tag_continue_the_previous_line():
    text = "[Memory]: Varga likes Landau.\nHe read it twice.\n[Task]: Lookup running."
    assert SignalParser().parse(text) == [
        SignalLine(tag="Memory", label=None, text="Varga likes Landau.\nHe read it twice."),
        SignalLine(tag="Task", label=None, text="Lookup running."),
    ]


def test_rows_before_the_first_tag_and_unknown_tags_belong_to_no_new_line():
    text = "# Turn\n[Context]: Spoken.\n[heard]: old tag"
    assert SignalParser().parse(text) == [
        SignalLine(tag="Context", label=None, text="Spoken.\n[heard]: old tag")
    ]


def test_a_person_label_keeps_its_spaces():
    assert SignalParser().parse("[Person: Anna Maria]: Hello.") == [
        SignalLine(tag="Person", label="Anna Maria", text="Hello.")
    ]
