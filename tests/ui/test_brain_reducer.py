from jarvis.contracts import (
    AgentChanged,
    MindActivity,
    QueueNoted,
    TranscriptionChanged,
    TurnProvisional,
    TurnRecorded,
    TurnWithdrawn,
    VadFrame,
)
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import WAVE_LENGTH, BrainState
from tests.contracts.samples import TS, TURN_RECORD

REDUCER = BrainReducer()


def turn(**fields) -> TurnRecorded:
    return TurnRecorded(ts=TS, record=TURN_RECORD.model_copy(update=fields))


def test_microphone_levels_enter_the_wave_on_a_decibel_scale():
    state = BrainState()
    for rms in (0.0, 0.001, 0.0316, 1.0):
        REDUCER.apply(state, VadFrame(ts=TS, prob=0.9, rms=rms, muted=False), 5.0)
    assert len(state.wave) == WAVE_LENGTH
    assert [round(level, 2) for level in state.wave[-4:]] == [0.0, 0.0, 0.5, 1.0]
    assert state.heard and not state.muted


def test_a_voice_turn_counts_and_pulses_the_responder():
    state = BrainState()
    REDUCER.apply(state, turn(speaker="user", injected_ids=[]), 2.0)
    assert state.turns == 1 and state.pulses == {"responder": 2.0}


def test_an_assistant_turn_sets_latency_and_the_end_mode():
    state = BrainState()
    REDUCER.apply(state, turn(), 7.0)
    assert (state.latency_ms, state.end_mode) == (620.0, "confident")
    assert state.spoke_ts == TS + 2.0


def test_a_provisional_utterance_holds_until_withdrawn_or_recorded():
    state = BrainState()
    risk = TurnProvisional(ts=TS, utterance_id="U-1", text="what is risk", end_ts=1.0)
    REDUCER.apply(state, risk, 2.0)
    assert state.provisional == {"U-1"}
    REDUCER.apply(state, TurnWithdrawn(ts=TS, utterance_id="U-1"), 4.0)
    assert not state.provisional
    REDUCER.apply(state, risk, 6.0)
    REDUCER.apply(state, turn(speaker="user", injected_ids=[]), 7.0)
    assert not state.provisional


def test_queue_notes_keep_the_last_twenty():
    state = BrainState()
    for index in range(25):
        REDUCER.apply(state, QueueNoted(ts=TS, kind="cut", text=f"n{index}"), float(index))
    assert len(state.notes) == 20 and state.notes[0] == (5.0, "cut", "n5")


def test_mind_activity_sets_generating_and_tool_running():
    state = BrainState()
    REDUCER.apply(state, MindActivity(ts=TS, generating=True, tool=False), 1.0)
    assert state.generating and not state.tool_running
    REDUCER.apply(state, MindActivity(ts=TS, generating=True, tool=True), 2.0)
    assert state.generating and state.tool_running
    REDUCER.apply(state, MindActivity(ts=TS, generating=False, tool=False), 3.0)
    assert not state.generating and not state.tool_running


def test_transcription_sets_its_flag():
    state = BrainState()
    REDUCER.apply(state, TranscriptionChanged(ts=TS, on=True, source="key"), 2.0)
    assert state.transcribing
    REDUCER.apply(state, TranscriptionChanged(ts=TS, on=False, source="key"), 4.0)
    assert not state.transcribing


def test_running_agents_keep_their_start_order_until_they_leave():
    state = BrainState()
    for agent_id, status, count in (
        ("a", "starting", 1),
        ("b", "starting", 2),
        ("a", "running", 2),
        ("a", "idle", 1),
        ("c", "running", 2),
    ):
        core = ord(agent_id) - ord("a") + 1
        event = AgentChanged(
            ts=TS, agent_id=agent_id, core=core, status=status, running_count=count
        )
        REDUCER.apply(state, event, 5.0)
    assert state.running_agents == ["b", "c"] and state.agents == 2
    assert state.lit_cores == [2, 3]
