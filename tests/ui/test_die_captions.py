from jarvis.contracts import PlaybackChanged, TurnStateChanged
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_captions import caption_text
from jarvis.ui.palette import BRASS, STEEL, WARM
from tests.contracts.samples import TS
from tests.ui.test_brain_reducer import partial

REDUCER = BrainReducer(show_partials=True)


def state_after(*events, now: float = 10.0) -> BrainState:
    state = BrainState()
    for event in events:
        REDUCER.apply(state, event, now)
    return state


def moved(new: str) -> TurnStateChanged:
    return TurnStateChanged(ts=TS, old="idle", new=new)


def test_the_ear_says_listening_while_the_owner_speaks_or_pauses():
    for new in ("user_speaking", "user_paused"):
        state = state_after(moved(new), partial("U-1", "so what did Knight write"))
        assert caption_text(state, 10.0)["ear"][:2] == ("listening", WARM)
        assert "so what" not in caption_text(state, 10.0)["ear"][2]


def test_the_ear_reads_idle_while_a_reply_of_nothing_holds_the_utterance_open():
    state = state_after(moved("user_thinking"), partial("U-1", "so what did Knight write"))
    assert caption_text(state, 10.0)["ear"][0] == "idle"


def test_the_mind_and_the_voice_think_then_the_voice_speaks():
    state = state_after(moved("answer_speaking"))
    captions = caption_text(state, 0.0)
    assert captions["voice"][:2] == ("thinking", BRASS)
    assert captions["responder"][:2] == ("thinking", BRASS)
    state = state_after(
        moved("answer_speaking"), PlaybackChanged(ts=TS, playing=True, utterance_id="U-1")
    )
    assert caption_text(state, 0.0)["voice"][:2] == ("speaking", STEEL)




def test_the_gpu_names_a_core_for_each_running_agent():
    state = BrainState(running_agents=["a", "b"], cores={"a": 4, "b": 2, "c": 1}, agents=2)
    word, color, line = caption_text(state, 0.0)["hands"]
    assert (word, color, line) == ("working", BRASS, "Core 2\nCore 4")
