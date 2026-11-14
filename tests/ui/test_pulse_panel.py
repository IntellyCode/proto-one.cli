import time

import pytest
from rich.console import Console

from jarvis.contracts import (
    HeartbeatTicked,
    MaintenanceFinished,
    SdkRunRecorded,
    SystemStatus,
    TraceShown,
    TurnRecorded,
    TurnStateChanged,
)
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.plate_view import PlateView
from jarvis.ui.pulse_card import PulseCard
from jarvis.ui.pulse_panel import PulsePanel, pulse_cards, pulse_grid
from tests.contracts.samples import HEARTBEAT_RECORD, SDK_RUN_RECORD, TS, TURN_RECORD
from tests.ui.test_worker_picker import relayout, running, text_of

REDUCER = BrainReducer(show_partials=True)


def cards_of(*events) -> dict:
    state = BrainState()
    for event in events:
        REDUCER.apply(state, event, 5.0)
    return {card.title: card for card in pulse_cards(state)}


def test_the_cards_list_every_part_with_a_sentence_and_a_last_run():
    cards = cards_of()
    assert list(cards) == ["Mind", "Reflection", "Heartbeat", "Sleep", "Light sleep", "Lessons",
                           "Character", "Memory"]
    assert all(card.now and card.last == "not run yet" for card in cards.values())


def test_the_light_sleep_card_names_gists_and_the_lexicon():
    now = cards_of()["Light sleep"].now
    assert "gists" in now and "names and terms" in now


def test_the_mind_card_shows_the_model_and_last_run():
    run = SDK_RUN_RECORD.model_copy(update={"role": "responder", "model": "haiku"})
    mind = cards_of(SdkRunRecorded(ts=TS, record=run))["Mind"]
    assert mind.model == "haiku" and mind.last.startswith("ran ")
    assert cards_of(TurnStateChanged(ts=TS, old="idle", new="user_speaking"))["Mind"].active


def mind_of(**fields) -> tuple[str, bool]:
    card = pulse_cards(BrainState(**fields))[0]
    return card.now, card.active


@pytest.mark.parametrize(
    ("fields", "now", "active"),
    [
        ({"systems": {"mind": SystemStatus(system="mind", status="loading", detail=None,
                                           took_s=None)}}, "Starting up.", False),
        ({"closing": True}, "Closing down.", False),
        ({"playing": True}, "Speaking to you.", True),
        ({"playing": True, "typing": True}, "Writing a reply.", True),
        ({"turn_state": "answer_speaking"}, "Thinking about a reply.", True),
        ({"user_muted": True}, "Microphone muted.", False),
        ({"turn_state": "user_speaking"}, "Listening to you.", True),
        ({"speech_active": True}, "Listening to you.", True),
        ({"turn_state": "user_paused"}, "Waiting for you to go on.", True),
        ({}, "Ready for what you say next.", False),
    ],
)
def test_the_mind_card_speaks_plainly_in_every_phase(fields: dict, now: str, active: bool):
    assert mind_of(**fields) == (now, active)


def test_a_pass_fills_its_card_and_the_verifier_appears_once_it_runs():
    first = MaintenanceFinished(ts=TS, role="lessons", job_id="C-1", summary="Two\nlessons.",
                                cost_usd=1.0)
    cards = cards_of(first)
    assert cards["Lessons"].now == "Two lessons." and cards["Lessons"].last.startswith("ran ")
    assert "Verifier" not in cards
    run = SDK_RUN_RECORD.model_copy(update={"role": "verifier"})
    assert "Verifier" in cards_of(SdkRunRecorded(ts=TS, record=run))


def test_a_tick_fills_the_heartbeat_card_in_words():
    record = HEARTBEAT_RECORD.model_copy(update={"summary": None, "outcome": "quiet"})
    cards = cards_of(HeartbeatTicked(ts=TS, record=record))
    assert cards["Heartbeat"].now == "Read a page and found nothing new."
    assert cards["Heartbeat"].last.startswith("ran ")


def test_a_paused_reading_shows_on_the_heartbeat_card():
    heartbeat = {card.title: card for card in pulse_cards(BrainState(reading_paused=True))}
    assert heartbeat["Heartbeat"].now == "Reading paused until you ask again."


def test_the_memory_card_counts_the_recalled_memories_of_the_last_turn():
    state = BrainState()
    record = TURN_RECORD.model_copy(update={"speaker": "user", "injected_ids": ["M-1", "M-2"]})
    REDUCER.apply(state, TurnRecorded(ts=TS, record=record), time.monotonic())
    memory = {card.title: card for card in pulse_cards(state)}["Memory"]
    assert memory.now == "Recalled 2 memories for the last turn."
    assert memory.last.startswith("ran ")
    assert memory.why == ""


def test_the_memory_card_says_why_jarvis_believes_the_traced_claim():
    trace = TraceShown(
        ts=TS, claim="The grant is due   Friday.",
        lines=["fact m-1: due Friday | from wiki/grant.md",
               "gist m-2: the call | from a conversation on 4 Nov"],
    )
    memory = cards_of(trace)["Memory"]
    assert memory.why == (
        "Why I believe The grant is due Friday: wiki/grant.md; a conversation on 4 Nov."
    )
    assert memory.last == f"ran {PlateView.clock(TS)}"
    assert cards_of(TraceShown(ts=TS, claim="A claim.", lines=[]))["Memory"].why == (
        "Why I believe A claim: nothing found."
    )


async def test_the_pulse_panel_lays_the_cards_three_to_a_row_and_takes_no_clicks():
    async with running() as (bus, app, pilot):
        app.show_view("work")
        await relayout(pilot)
        panel = app.query_one(PulsePanel)
        lines = text_of(panel).splitlines()
        assert lines[0].strip() == "Pulse"
        assert all(title in lines[1] for title in ("Mind", "Reflection", "Heartbeat"))
        assert all(title in " ".join(lines) for title in ("Sleep", "Light sleep", "Lessons"))
        assert not panel.can_focus
        await pilot.click(PulsePanel, offset=(4, 1))
        assert app.focused is not panel


async def test_a_long_sentence_wraps_across_the_card_and_keeps_every_word():
    sentence = " ".join(f"word{k}" for k in range(1, 11))
    async with running(size=(100, 42)) as (bus, app, pilot):
        bus.publish(MaintenanceFinished(ts=TS, role="lessons", job_id="J", summary=sentence,
                                        cost_usd=None))
        app.show_view("work")
        await relayout(pilot)
        text = text_of(app.query_one(PulsePanel))
        assert all(f"word{k}" in text for k in range(1, 11))


def render(cards: list[PulseCard], width: int, folded: bool = False) -> list[str]:
    console = Console(width=width, record=True, file=open("/dev/null", "w"))
    console.print(pulse_grid(cards, folded))
    return console.export_text().splitlines()


def sample_cards(now: str = "Ready.", active: bool = False) -> list[PulseCard]:
    return [
        PulseCard(title="Mind", model="haiku", now=now, last="ran 10:00", active=active),
        PulseCard(title="Heartbeat", model="sonnet", now="Short.", last="ran 10:01"),
        PulseCard(title="Memory", model="", now="x", last="not run yet", why="Why: a source."),
        PulseCard(title="Sleep", model="opus", now="Short.", last="ran 09:00"),
    ]


@pytest.mark.parametrize("width", [120, 200])
def test_the_last_run_sits_at_the_right_edge_of_every_column(width: int):
    lines = render(sample_cards(), width)
    ends = [lines[0].index(text) + len(text) for text in ("ran 10:00", "ran 10:01", "not run yet")]
    bars = [at for at, char in enumerate(lines[0]) if char == "▎"]
    assert [end + 3 for end in ends[:2]] == bars[1:] and ends[2] == width
    assert lines[5].index("ran 09:00") + 9 == ends[0]


@pytest.mark.parametrize("active", [False, True])
def test_the_model_and_the_last_run_keep_a_gap_in_every_state(active: bool):
    for width in (120, 200):
        head = render(sample_cards(active=active), width)[0]
        assert "haiku  " in head and "haikuran" not in head
    narrow = render([PulseCard(title="Heartbeat", model="sonnet", now="x", last="ran 10:01")], 80)
    assert "…" in narrow[0] and "  ran 10:01" in narrow[0]


@pytest.mark.parametrize("width", [120, 200])
def test_every_card_has_the_same_height_and_a_long_text_ends_in_an_ellipsis(width: int):
    long = " ".join(f"word{k}" for k in range(1, 80))
    lines = render(sample_cards(now=long), width)
    assert len(lines) == 10 and lines[4].strip() == ""
    assert lines[5].lstrip("▎ ").startswith("Sleep")
    assert lines[3].split("▎")[1].rstrip().endswith("…")
    assert "word79" not in "\n".join(lines)


def test_a_folded_card_is_one_line_high_whatever_it_says():
    long = " ".join(["word"] * 80)
    lines = render(sample_cards(now=long), 120, folded=True)
    assert len(lines) == 2 and "word" not in "\n".join(lines)
