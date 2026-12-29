import datetime

from jarvis.contracts import ExchangeSummary
from jarvis.personality.time_sense import TimeSense
from jarvis.transcript.transcript_lines import TranscriptLines
from tests.fakes.owner import owner
from tests.memory.samples import turn


def stamp(ts: float) -> str:
    return f"[{datetime.datetime.fromtimestamp(ts):%Y-%m-%d %H:%M}]"


def test_a_turn_line_names_its_speaker_and_carries_its_date(time_sense: TimeSense):
    lines = TranscriptLines(owner(), "Jarvis", time_sense)
    user = turn("T-1", "C-1", 1_000.0, "Draft the email.", speaker="user")
    assistant = turn("T-2", "C-1", 1_002.0, "Right, open with the name.", speaker="assistant")
    assert lines.lines([user, assistant], []) == [
        f"{stamp(1_000.0)} Alex: Draft the email.",
        f"{stamp(1_002.0)} Jarvis [reply]: Right, open with the name.",
    ]


def test_a_reflex_opener_reads_as_its_own_row_before_the_reply_row(time_sense: TimeSense):
    lines = TranscriptLines(owner(), "Jarvis", time_sense)
    assistant = turn(
        "T-2",
        "C-1",
        1_002.0,
        "Right, I'll draft it.",
        speaker="assistant",
        opener_text="Right,",
    )
    assert lines.lines([assistant], []) == [
        f"{stamp(1_002.0)} Jarvis [reflex]: Right,",
        f"{stamp(1_002.0)} Jarvis [reply]: I'll draft it.",
    ]


def test_an_opener_without_words_after_it_reads_as_one_row(time_sense: TimeSense):
    lines = TranscriptLines(owner(), "Jarvis", time_sense)
    assistant = turn("T-2", "C-1", 1_002.0, "Right,", speaker="assistant", opener_text="Right,")
    assert lines.lines([assistant], []) == [f"{stamp(1_002.0)} Jarvis [reflex]: Right,"]


def test_a_cut_after_the_opener_ends_the_reflex_row_and_no_reply_row_follows(time_sense: TimeSense):
    lines = TranscriptLines(owner(), "Jarvis", time_sense)
    cut_inside = turn(
        "T-2",
        "C-1",
        1_002.0,
        "Mm, I\u2026",
        speaker="assistant",
        opener_text="Mm, I",
    )
    cut_after = turn(
        "T-3",
        "C-1",
        1_003.0,
        "Mm, I see.\u2026",
        speaker="assistant",
        opener_text="Mm, I see.",
    )
    assert lines.lines([cut_inside], []) == [f"{stamp(1_002.0)} Jarvis [reflex]: Mm, I\u2026"]
    assert lines.lines([cut_after], []) == [f"{stamp(1_003.0)} Jarvis [reflex]: Mm, I see.\u2026"]


def test_an_interrupted_reply_ends_in_the_cut_mark(time_sense: TimeSense):
    lines = TranscriptLines(owner(), "Jarvis", time_sense)
    stopped = turn(
        "T-2",
        "C-1",
        1_002.0,
        "The draft is",
        speaker="assistant",
        was_interrupted=True,
    )
    assert lines.lines([stopped], []) == [f"{stamp(1_002.0)} Jarvis [reply]: The draft is\u2026"]


def test_an_agent_report_turn_reads_with_its_label(time_sense: TimeSense):
    lines = TranscriptLines(owner(), "Jarvis", time_sense)
    report = turn(
        "T-3",
        "C-1",
        1_003.0,
        "The draft is ready.",
        speaker="assistant",
        source="agent_report",
    )
    assert lines.lines([report], []) == [
        f"{stamp(1_003.0)} Jarvis [agent report]: The draft is ready."
    ]


def test_each_summary_is_placed_before_the_next_turn_and_carries_its_date(time_sense: TimeSense):
    lines = TranscriptLines(owner(), "Jarvis", time_sense)
    turns = [
        turn("T-1", "C-1", 1_000.0, "Draft it.", speaker="user"),
        turn("T-2", "C-1", 1_002.0, "Done.", speaker="assistant", bridge_text=""),
    ]
    exchanges = [
        ExchangeSummary(ref="E-1", conversation_id="C-1", ts=999.0, summary="early"),
        ExchangeSummary(ref="E-2", conversation_id="C-1", ts=1_001.0, summary="between"),
        ExchangeSummary(ref="E-3", conversation_id="C-1", ts=1_003.0, summary="late"),
    ]
    assert lines.lines(turns, exchanges) == [
        f"{stamp(999.0)} (Jarvis's tools: early)",
        f"{stamp(1_000.0)} Alex: Draft it.",
        f"{stamp(1_001.0)} (Jarvis's tools: between)",
        f"{stamp(1_002.0)} Jarvis [reply]: Done.",
        f"{stamp(1_003.0)} (Jarvis's tools: late)",
    ]
