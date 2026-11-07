from jarvis.contracts import HeartbeatTicked, TurnRecorded, TurnStateChanged, TurnView
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_captions import caption_text
from jarvis.ui.die_part import CAPTIONS
from jarvis.ui.palette import BRASS, INK_DIM, STEEL, WARM
from tests.contracts.samples import HEARTBEAT_RECORD, TS, TURN_RECORD
from tests.ui.test_brain_reducer import partial, worker

REDUCER = BrainReducer(show_partials=True)


def view(state: str, p_end: float | None = None, hold: str | None = None) -> TurnView:
    return TurnView(state=state, p_end=p_end, hold_reason=hold, held_since_ts=None)


def state_after(*events, now: float = 10.0) -> BrainState:
    state = BrainState()
    for event in events:
        REDUCER.apply(state, event, now)
    return state


def moved(new: str) -> TurnStateChanged:
    return TurnStateChanged(ts=TS, old="idle", new=new)


def test_idle_captions_name_every_function_quietly():
    captions = caption_text(BrainState(), view("idle"), 0.0)
    assert set(captions) == set(CAPTIONS)
    assert captions["responder"][:2] == ("ready", INK_DIM)
    assert captions["ear"][0] == "at rest"
    assert captions["hands"][2] == ["workers · none running", "0 done · $0.00"]


def test_listening_quotes_the_partial_and_the_end_of_turn_hold():
    state = state_after(moved("user_paused"), partial("U-1", "so what did Knight write about it"))
    ear = caption_text(state, view("user_paused", 0.31, "filler"), 10.0)["ear"]
    assert ear[:2] == ("holding", WARM)
    assert ear[2] == ['ear · "…ght write about it"', "p_end 0.31 · hold: filler"]


def test_speaking_shows_the_lane_and_the_clause():
    state = state_after(moved("bridge_speaking"))
    assert caption_text(state, view("idle"), 0.0)["voice"][:2] == ("bridge lane", BRASS)
    state = state_after(moved("answer_speaking"))
    state.clause = "Knight calls it uncertainty"
    voice = caption_text(state, view("idle"), 0.0)["voice"]
    assert voice[:2] == ("answer lane", STEEL)
    assert voice[2][0] == 'voice · "Knight calls it un…"'
    assert caption_text(state, view("idle"), 0.0)["responder"][0] == "composing"


def test_workers_recalls_and_ticks_light_their_captions():
    state = state_after(
        worker("running"),
        TurnRecorded(ts=TS, record=TURN_RECORD),
        HeartbeatTicked(ts=TS, record=HEARTBEAT_RECORD),
    )
    captions = caption_text(state, view("idle"), 11.0)
    assert captions["hands"] == ("1 running", BRASS, ["workers · high · K-1 running"])
    assert captions["memory"][:2] == ("2 recalled", BRASS)
    assert caption_text(state, view("idle"), 20.0)["memory"][1] == INK_DIM
    assert captions["pulse"][:2] == ("finding", BRASS)
    assert captions["pulse"][2][1] == "PoliticalRiskWiki/index.md"


def test_a_finished_worker_counts_with_its_cost():
    done = worker("done").model_copy(update={"cost_usd": 0.42})
    assert caption_text(state_after(done), view("idle"), 0.0)["hands"][2][1] == "1 done · $0.42"
