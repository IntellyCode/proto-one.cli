from jarvis.contracts import (
    ClauseStarted,
    ConversationStarted,
    HeartbeatTicked,
    MaintenanceFinished,
    MindActivity,
    PartialTranscript,
    PlaybackChanged,
    ProposalResolved,
    QueueNoted,
    SdkRunRecorded,
    TranscriptionChanged,
    TurnProvisional,
    TurnRecorded,
    TurnStateChanged,
    TurnWithdrawn,
    VadFrame,
    Word,
    WorkerEvent,
)
from jarvis.ui.brain_reducer import BrainReducer
from jarvis.ui.brain_state import WAVE_LENGTH, BrainState
from tests.contracts.samples import (
    HEARTBEAT_RECORD,
    SDK_RUN_RECORD,
    TS,
    TURN_RECORD,
    WORKER_TASK_RECORD,
)

REDUCER = BrainReducer(show_partials=True)


def worker(status: str) -> WorkerEvent:
    record = WORKER_TASK_RECORD
    return WorkerEvent(
        ts=TS, task_id=record.task_id, conversation_id=record.conversation_id,
        origin_turn_id=record.origin_turn_id, status=status,
        effort=record.effort, summary=f"{record.task_id} {status}", speech=None, detail=None,
        sources=[], priority=3, cost_usd=None, error=None,
    )


def turn(**fields) -> TurnRecorded:
    return TurnRecorded(ts=TS, record=TURN_RECORD.model_copy(update=fields))


def partial(utterance_id: str, text: str, words: list[Word] | None = None) -> PartialTranscript:
    return PartialTranscript(ts=TS, utterance_id=utterance_id, text=text, words=words or [])


def timed(*pieces: tuple[str, float]) -> list[Word]:
    return [Word(text=text, start_ts=start, end_ts=start + 0.3) for text, start in pieces]


def test_a_cancelled_task_and_an_ended_companion_leave_the_work_list():
    state = BrainState()
    REDUCER.apply(state, worker("running"), 1.0)
    REDUCER.apply(state, worker("cancelled"), 2.0)
    assert state.workers == {}
    REDUCER.apply(state, worker("waiting"), 3.0)
    REDUCER.apply(state, worker("done").model_copy(update={"quiet": True}), 4.0)
    assert state.workers == {}
    REDUCER.apply(state, worker("done"), 5.0)
    assert list(state.workers) == [WORKER_TASK_RECORD.task_id]


def test_microphone_levels_enter_the_wave_on_a_decibel_scale():
    state = BrainState()
    for rms in (0.0, 0.001, 0.0316, 1.0):
        REDUCER.apply(state, VadFrame(ts=TS, prob=0.9, rms=rms, muted=False), 5.0)
    assert len(state.wave) == WAVE_LENGTH
    assert [round(level, 2) for level in state.wave[-4:]] == [0.0, 0.0, 0.5, 1.0]
    assert state.heard and not state.muted


def test_a_voice_final_closes_its_utterance_and_hides_late_partials():
    state = BrainState()
    REDUCER.apply(state, partial("U-1", "what is"), 1.0)
    assert state.partials == {"U-1": "what is"}
    REDUCER.apply(state, turn(speaker="user", injected_ids=[]), 2.0)
    REDUCER.apply(state, partial("U-1", "what is risk"), 3.0)
    REDUCER.apply(state, partial("U-2", "and"), 3.0)
    assert state.partials == {"U-2": "and"}
    assert state.turns == 1 and state.pulses == {"responder": 2.0}


def test_an_assistant_turn_sets_latency_and_the_recall():
    state = BrainState()
    REDUCER.apply(state, turn(), 7.0)
    assert (state.latency_ms, state.end_mode) == (620.0, "confident")
    assert (state.recalled, state.recall_ts, state.pulses) == (["M-1", "M-2"], 7.0, {"memory": 7.0})
    assert state.spoke_ts == TS + 2.0


def test_leaving_the_speaking_states_clears_the_clause():
    state = BrainState(clause="Knight calls it")
    REDUCER.apply(state, TurnStateChanged(ts=TS, old="idle", new="answer_speaking"), 1.0)
    assert state.clause == "Knight calls it"
    REDUCER.apply(state, TurnStateChanged(ts=TS, old="answer_speaking", new="idle"), 2.0)
    assert (state.turn_state, state.clause) == ("idle", None)


def test_clause_starts_collect_per_utterance_until_playback_goes_idle():
    state = BrainState()
    REDUCER.apply(state, ClauseStarted(ts=TS, utterance_id="U-1", clause_id="U-1-0",
                                       text="First.", seconds=1.5), 1.0)
    REDUCER.apply(state, ClauseStarted(ts=TS, utterance_id="U-1", clause_id="U-1-1",
                                       text="Second.", seconds=None), 2.0)
    assert state.reply == [("First.", 1.0, 1.5), ("Second.", 2.0, None)]
    REDUCER.apply(state, ClauseStarted(ts=TS, utterance_id="U-2", clause_id="U-2-0",
                                       text="Next.", seconds=None), 3.0)
    assert state.reply == [("Next.", 3.0, None)]
    REDUCER.apply(state, PlaybackChanged(ts=TS, playing=False, utterance_id=None), 4.0)
    assert state.reply == []


def test_background_events_fill_their_functions():
    state = BrainState(turns=3)
    passes = MaintenanceFinished(ts=TS, role="sleep_agent", job_id="J-1", summary="2 gists",
                                 cost_usd=0.04)
    REDUCER.apply(state, worker("running"), 1.0)
    REDUCER.apply(state, worker("done"), 2.0)
    REDUCER.apply(state, HeartbeatTicked(ts=TS, record=HEARTBEAT_RECORD), 3.0)
    REDUCER.apply(state, passes, 4.0)
    REDUCER.apply(state, SdkRunRecorded(ts=TS, record=SDK_RUN_RECORD), 5.0)
    REDUCER.apply(state, ProposalResolved(ts=TS, proposal_id="Q", source_ref="K",
                                          outcome="delivered"), 6.0)
    REDUCER.apply(state, ConversationStarted(ts=TS, conversation_id="C-2"), 7.0)
    assert state.workers["K-1"].status == "done"
    assert state.beats == [HEARTBEAT_RECORD] and state.beat_ts == 3.0
    assert state.passes == [passes] and state.runs == [SDK_RUN_RECORD]
    assert state.pulses == {"hands": 2.0, "pulse": 3.0, "sleep": 4.0, "voice": 6.0}
    assert state.turns == 0


def test_a_provisional_turn_hides_its_partials_until_withdrawn_or_recorded():
    state = BrainState()
    REDUCER.apply(state, partial("U-1", "what is"), 1.0)
    risk = TurnProvisional(ts=TS, utterance_id="U-1", text="what is risk", end_ts=1.0)
    REDUCER.apply(state, risk, 2.0)
    REDUCER.apply(state, partial("U-1", "what is risk and"), 3.0)
    assert state.provisional == {"U-1": "what is risk"} and state.partials == {}
    REDUCER.apply(state, TurnWithdrawn(ts=TS, utterance_id="U-1"), 4.0)
    words = timed(("what", 0.0), ("is", 0.3), ("risk", 0.6), ("and", 1.0), ("return", 1.3))
    REDUCER.apply(state, partial("U-1", "what is risk and return", words), 5.0)
    assert state.provisional == {} and state.partials == {"U-1": "and return"}
    REDUCER.apply(state, risk, 6.0)
    REDUCER.apply(state, turn(speaker="user", injected_ids=[]), 7.0)
    assert state.provisional == {} and "U-1" in state.closed


def test_a_withdrawn_turn_keeps_its_words_and_the_live_line_shows_the_later_ones():
    state = BrainState()
    shown = TurnProvisional(ts=TS, utterance_id="U-1", text="Do it now", end_ts=1.9)
    REDUCER.apply(state, shown, 1.0)
    REDUCER.apply(state, TurnWithdrawn(ts=TS, utterance_id="U-1"), 2.0)
    words = timed(("Do", 1.0), ("it", 1.3), ("now", 1.6), ("and", 2.0), ("then", 2.3))
    REDUCER.apply(state, partial("U-1", "Do it now and then", words), 3.0)
    assert state.partials == {"U-1": "and then"} and state.shown_until == {"U-1": 1.9}
    again = TurnProvisional(ts=TS, utterance_id="U-1", text="Do it now and", end_ts=2.3)
    REDUCER.apply(state, again, 4.0)
    assert state.provisional == {"U-1": "Do it now and"} and state.shown_until == {}


def test_a_re_split_early_word_leaves_the_live_line_at_the_withdrawn_time():
    state = BrainState()
    shown = TurnProvisional(ts=TS, utterance_id="U-1", text="Doit now", end_ts=1.9)
    REDUCER.apply(state, shown, 1.0)
    REDUCER.apply(state, TurnWithdrawn(ts=TS, utterance_id="U-1"), 2.0)
    words = timed(("Do", 1.0), ("it", 1.3), ("now", 1.6), ("and", 2.0))
    REDUCER.apply(state, partial("U-1", "Do it now and", words), 3.0)
    assert state.partials == {"U-1": "and"}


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


def test_a_turn_that_leaves_its_utterance_open_trims_the_live_partial_to_the_later_words():
    state = BrainState()
    words = timed(("remind", 0.0), ("me", 0.3), ("and", 1.2), ("also", 1.5))
    REDUCER.apply(state, partial("U-1", "remind me and also", words), 1.0)
    recorded = TurnRecorded(
        ts=TS,
        record=TURN_RECORD.model_copy(
            update={"speaker": "user", "channel": "voice", "utterance_id": "U-1", "t_end": 0.9}
        ),
        utterance_open=True,
    )
    REDUCER.apply(state, recorded, 2.0)
    assert "U-1" not in state.closed
    REDUCER.apply(state, partial("U-1", "remind me and also", words), 3.0)
    assert state.partials == {"U-1": "and also"}
    REDUCER.apply(state, turn(speaker="user", channel="voice", utterance_id="U-1"), 4.0)
    assert "U-1" in state.closed


def test_transcription_keeps_its_speech_off_the_screen_and_clears_it_at_each_change():
    state = BrainState()
    REDUCER.apply(state, partial("U-1", "earlier words"), 1.0)
    REDUCER.apply(state, TranscriptionChanged(ts=TS, on=True, source="key"), 2.0)
    assert state.transcribing
    assert state.partials == {}
    REDUCER.apply(state, partial("U-2", "dictated words"), 3.0)
    provisional = TurnProvisional(ts=TS, utterance_id="U-2", text="dictated", end_ts=TS)
    REDUCER.apply(state, provisional, 3.0)
    assert (state.partials, state.provisional) == ({}, {})
    REDUCER.apply(state, TranscriptionChanged(ts=TS, on=False, source="key"), 4.0)
    assert not state.transcribing
    REDUCER.apply(state, partial("U-3", "to Jarvis"), 5.0)
    assert "U-3" in state.partials


def test_a_dictated_utterance_stays_off_the_screen_after_transcription_ends():
    state = BrainState()
    REDUCER.apply(state, TranscriptionChanged(ts=TS, on=True, source="key"), 1.0)
    REDUCER.apply(state, partial("U-1", "the last dictated"), 2.0)
    REDUCER.apply(state, TranscriptionChanged(ts=TS, on=False, source="key"), 3.0)
    REDUCER.apply(state, partial("U-1", "the last dictated words"), 4.0)
    provisional = TurnProvisional(ts=TS, utterance_id="U-1", text="the last", end_ts=TS)
    REDUCER.apply(state, provisional, 4.0)
    assert (state.partials, state.provisional) == ({}, {})
