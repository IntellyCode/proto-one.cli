from jarvis.contracts import (
    HeartbeatTicked,
    MaintenanceFinished,
    SdkRunRecorded,
    TraceShown,
)
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.plate_view import PlateView
from jarvis.ui.pulse_panel import PulsePanel, pulse_cards
from tests.contracts.samples import HEARTBEAT_RECORD, SDK_RUN_RECORD, TS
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
                           "Skills", "Character", "Memory"]
    assert all(card.now and card.last == "not run yet" for card in cards.values())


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
