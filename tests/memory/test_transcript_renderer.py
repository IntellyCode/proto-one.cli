from jarvis.memory.transcript_renderer import TranscriptRenderer
from tests.fakes.owner import owner
from tests.memory.samples import turn


def test_render_labels_the_owner_by_the_name_at_each_render():
    named = owner(None)
    renderer = TranscriptRenderer(named)
    turns = [turn("T-1", "C-1", 1.0, "Hello.", speaker="user", person_id="owner")]
    assert renderer.render(turns, with_ids=False) == "[Person: the owner]: Hello."
    named.name = "Alex"
    assert renderer.render(turns, with_ids=False) == "[Person: Alex]: Hello."


def test_render_writes_paradigm_lines_with_and_without_ids():
    turns = [
        turn("T-1", "C-1", 1.0, "What is ambiguity aversion?", speaker="user"),
        turn("T-2", "C-1", 2.0, "A preference for known risks.", speaker="assistant"),
    ]
    renderer = TranscriptRenderer(owner())
    assert renderer.render(turns) == (
        "[Person: Alex]: [T-1] What is ambiguity aversion?\n"
        "[Said aloud]: [T-2] A preference for known risks."
    )
    assert renderer.render(turns, with_ids=False) == (
        "[Person: Alex]: What is ambiguity aversion?\n[Said aloud]: A preference for known risks."
    )


def test_a_typed_turn_opens_with_the_typed_mark():
    turns = [
        turn("T-1", "C-1", 1.0, "hello", speaker="user", channel="text", person_id="owner")
    ]
    assert TranscriptRenderer(owner()).render(turns).endswith(
        "[T-1] (typed at the keyboard) hello"
    )

