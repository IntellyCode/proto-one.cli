import datetime

from jarvis.contracts import ExchangeSummary
from jarvis.reflector.transcript_lines import TranscriptLines
from tests.fakes.owner import owner
from tests.memory.samples import turn


def test_a_turn_line_names_its_speaker_and_joins_the_bridge_text():
    lines = TranscriptLines(owner(), "Jarvis")
    user = turn("T-1", "C-1", 1_000.0, "Draft the email.", speaker="user")
    assistant = turn(
        "T-2", "C-1", 1_002.0, "open with the name.", speaker="assistant", bridge_text="Right,"
    )
    assert lines.line(user) == "Alex: Draft the email."
    assert lines.line(assistant) == "Jarvis [reply]: Right, open with the name."


def test_a_reflex_opener_reads_as_its_own_row_before_the_reply_row():
    lines = TranscriptLines(owner(), "Jarvis")
    assistant = turn(
        "T-2",
        "C-1",
        1_002.0,
        "Right, I'll draft it.",
        speaker="assistant",
        bridge_text="",
        opener_text="Right,",
    )
    assert lines.line(assistant) == "Jarvis [reflex]: Right,\nJarvis [reply]: I'll draft it."


def test_an_opener_without_words_after_it_reads_as_one_row():
    lines = TranscriptLines(owner(), "Jarvis")
    assistant = turn(
        "T-2", "C-1", 1_002.0, "Right,", speaker="assistant", bridge_text="", opener_text="Right,"
    )
    assert lines.line(assistant) == "Jarvis [reflex]: Right,"


def test_a_cut_after_the_opener_ends_the_reflex_row_and_no_reply_row_follows():
    lines = TranscriptLines(owner(), "Jarvis")
    cut_inside = turn(
        "T-2",
        "C-1",
        1_002.0,
        "Mm, I\u2026",
        speaker="assistant",
        bridge_text="",
        opener_text="Mm, I",
    )
    cut_after = turn(
        "T-3",
        "C-1",
        1_003.0,
        "Mm, I see.\u2026",
        speaker="assistant",
        bridge_text="",
        opener_text="Mm, I see.",
    )
    assert lines.line(cut_inside) == "Jarvis [reflex]: Mm, I\u2026"
    assert lines.line(cut_after) == "Jarvis [reflex]: Mm, I see.\u2026"


def test_an_agent_report_turn_reads_with_its_label():
    lines = TranscriptLines(owner(), "Jarvis")
    report = turn(
        "T-3",
        "C-1",
        1_003.0,
        "The draft is ready.",
        speaker="assistant",
        bridge_text="",
        source="agent_report",
    )
    assert lines.line(report) == "Jarvis [agent report]: The draft is ready."


def test_lines_stamp_the_day_once_and_place_each_summary_before_the_next_turn():
    lines = TranscriptLines(owner(), "Jarvis")
    turns = [
        turn("T-1", "C-1", 1_000.0, "Draft it.", speaker="user"),
        turn("T-2", "C-1", 1_002.0, "Done.", speaker="assistant", bridge_text=""),
    ]
    exchanges = [
        ExchangeSummary(ref="E-1", conversation_id="C-1", ts=999.0, summary="early"),
        ExchangeSummary(ref="E-2", conversation_id="C-1", ts=1_001.0, summary="between"),
        ExchangeSummary(ref="E-3", conversation_id="C-1", ts=1_003.0, summary="late"),
    ]
    day = datetime.datetime.fromtimestamp(1_000.0).strftime("%Y-%m-%d %H:%M")
    clock = datetime.datetime.fromtimestamp(1_002.0).strftime("%H:%M")
    assert lines.lines(turns, exchanges) == [
        "(Jarvis's tools: early)",
        f"[{day}] Alex: Draft it.",
        "(Jarvis's tools: between)",
        f"[{clock}] Jarvis [reply]: Done.",
        "(Jarvis's tools: late)",
    ]
