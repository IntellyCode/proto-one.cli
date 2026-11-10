from jarvis.contracts import (
    HeartbeatTicked,
    PlaybackChanged,
    TurnRecorded,
    TurnStateChanged,
)
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_captions import caption_text
from jarvis.ui.die_part import CAPTIONS
from jarvis.ui.palette import BRASS, INK_DIM, STEEL, WARM
from tests.contracts.samples import HEARTBEAT_RECORD, TS, TURN_RECORD
from tests.ui.test_brain_reducer import partial, worker

REDUCER = BrainReducer(show_partials=True)


def state_after(*events, now: float = 10.0) -> BrainState:
    state = BrainState()
    for event in events:
        REDUCER.apply(state, event, now)
    return state


def moved(new: str) -> TurnStateChanged:
    return TurnStateChanged(ts=TS, old="idle", new=new)


def test_idle_captions_name_every_function_with_a_state_word_only():
    captions = caption_text(BrainState(), 0.0)
    assert set(captions) == set(CAPTIONS)
    assert captions["responder"][:2] == ("idle", INK_DIM)
    assert captions["ear"][:2] == ("idle", INK_DIM)
    assert all(0 < len(caption[2]) <= 27 for caption in captions.values())


def test_the_ear_says_listening_while_the_owner_speaks_or_pauses():
    for new in ("user_speaking", "user_paused", "user_thinking"):
        state = state_after(moved(new), partial("U-1", "so what did Knight write"))
        assert caption_text(state, 10.0)["ear"][:2] == ("listening", WARM)
        assert "so what" not in caption_text(state, 10.0)["ear"][2]


def test_the_mind_and_the_voice_think_then_the_voice_speaks():
    state = state_after(moved("answer_speaking"))
    captions = caption_text(state, 0.0)
    assert captions["voice"][:2] == ("thinking", BRASS)
    assert captions["responder"][:2] == ("thinking", BRASS)
    state = state_after(
        moved("answer_speaking"), PlaybackChanged(ts=TS, playing=True, utterance_id="U-1")
    )
    assert caption_text(state, 0.0)["voice"][:2] == ("speaking", STEEL)


def test_a_user_pause_leaves_the_responder_idle():
    state = state_after(moved("user_thinking"))
    assert caption_text(state, 0.0)["responder"][0] == "idle"


def test_workers_recalls_and_ticks_light_their_captions():
    state = state_after(
        worker("running"),
        TurnRecorded(ts=TS, record=TURN_RECORD),
        HeartbeatTicked(ts=TS, record=HEARTBEAT_RECORD),
    )
    captions = caption_text(state, 11.0)
    assert captions["hands"][:2] == ("working", BRASS)
    assert captions["memory"][:2] == ("recalled", BRASS)
    assert captions["pulse"][:2] == ("finding", BRASS)
    assert caption_text(state, 20.0)["memory"][:2] == ("idle", INK_DIM)


def test_a_finished_worker_leaves_the_hands_idle():
    hands = caption_text(state_after(worker("done")), 0.0)["hands"]
    assert hands[:2] == ("idle", INK_DIM) and hands[2] == "1 done · $0.00"
