import asyncio
from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.contracts import FinalTranscript, TurnProvisional, TurnWithdrawn
from jarvis.turns.turn_state_machine import TurnStateMachine
from jarvis.turns.utterance_tracker import UtteranceTracker
from tests.turns.fakes import (
    FakeReply,
    FakeSpeechInput,
    RecordingBus,
    tokens,
    words,
)

TURNS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").turns
NOW = 1_000_000.0


class Responder:
    """Responder recording each line it hears and the reply it returns for it."""

    def __init__(self):
        self.started: list[tuple[str, float, FakeReply]] = []

    def listen(self, line, utterance_id: str, audio_end_ts: float):
        """Records the line and returns a reply that waits for the test."""
        reply = FakeReply()
        self.started.append((line.text, audio_end_ts, reply))
        return reply

    def expect_more(self):
        """Takes the speech that resumes."""

    def drop_draft(self):
        """Takes the dropped draft."""


def final(text: str, end: float) -> FinalTranscript:
    return FinalTranscript(
        ts=end,
        utterance_id="U-1",
        text=text,
        raw_text=text,
        words=words(text, end),
        tokens=tokens(text, end),
        corrections=[],
        t_start=end - 1,
        t_end=end,
        mean_confidence=None,
    )


def grown(earlier: FinalTranscript, extra: str, end: float) -> FinalTranscript:
    """Returns `earlier` followed by the words `extra`, the last ending at `end`."""
    new = words(extra, end)
    return earlier.model_copy(
        update={
            "text": f"{earlier.text} {extra}",
            "raw_text": f"{earlier.text} {extra}",
            "words": [*earlier.words, *new],
            "tokens": [*earlier.tokens, *tokens(extra, end)],
            "t_end": end,
        }
    )


Parts = tuple[UtteranceTracker, TurnStateMachine, Responder, FakeSpeechInput]
BUS = RecordingBus()


def tracker() -> Parts:
    machine = TurnStateMachine(RecordingBus())
    responder = Responder()
    speech_in = FakeSpeechInput()
    utterance = UtteranceTracker(
        TURNS,
        machine,
        responder,
        0.5,
        speech_in,
        bus=BUS,
        now=lambda: NOW,
    )
    BUS.events.clear()
    return utterance, machine, responder, speech_in


async def paused(text: str = "what is the plan") -> Parts:
    utterance, machine, responder, speech_in = tracker()
    utterance.speech_started(NOW, NOW)
    utterance.stopped(NOW + 1.0)
    speech_in.final = final(text, NOW + 1.0)
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    return utterance, machine, responder, speech_in


async def test_the_pause_opens_after_the_start_silence_and_starts_the_reply_on_the_transcript():
    utterance, machine, responder, speech_in = tracker()
    utterance.speech_started(NOW, NOW)
    utterance.stopped(NOW + 1.0)
    speech_in.final = final("what is the plan", NOW + 1.0)
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s - 0.05)
    assert machine.state == "user_speaking"
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    assert machine.state == "user_paused"
    assert [(text, end) for text, end, _ in responder.started] == [("what is the plan", NOW + 1.0)]


async def test_a_ready_reply_commits_on_the_transcript_it_started_on():
    utterance, _, responder, _ = await paused()
    draft = responder.started[-1][2]
    assert utterance.advance(NOW + 2.0) is None
    draft.mark_ready("words")
    committed, reply = utterance.advance(NOW + 2.0)
    assert (committed.text, committed.t_end, reply) == ("what is the plan", NOW + 1.0, draft)


async def test_a_waiting_reply_commits_once_the_silence_reaches_the_commit_floor():
    utterance, _, responder, _ = await paused()
    responder.started[-1][2].mark_ready("words")
    assert utterance.advance(NOW + 1.0 + TURNS.commit_silence_s - 0.5) is None
    assert utterance.advance(NOW + 1.0 + TURNS.commit_silence_s)


async def test_speech_inside_the_commit_floor_resumes_the_pause_without_a_commit():
    utterance, machine, responder, _ = await paused()
    responder.started[-1][2].mark_ready("words")
    assert utterance.advance(NOW + 1.7) is None
    utterance.speech_started(NOW + 1.7, NOW + 1.7)
    assert machine.state == "user_speaking"


async def test_a_reply_that_reaches_a_tool_call_commits_the_turn():
    utterance, machine, responder, _ = await paused()
    responder.started[-1][2].mark_ready("tool")
    assert utterance.advance(NOW + 2.0)
    assert machine.state != "user_thinking"


async def test_a_reply_of_nothing_holds_the_utterance_open_until_the_silent_close():
    utterance, machine, responder, _ = await paused()
    responder.started[-1][2].mark_ready("nothing")
    assert utterance.advance(NOW + 1.5) is None
    assert machine.state == "user_thinking"
    assert utterance.advance(NOW + 1.0 + TURNS.silent_close_s)


async def test_speech_in_a_pause_ends_the_pause_and_the_generation_runs_on():
    utterance, machine, responder, _ = await paused()
    utterance.speech_started(NOW + 1.6, NOW + 1.6)
    assert machine.state == "user_speaking"
    assert len(BUS.of(TurnWithdrawn)) == 1


async def test_a_second_pause_sends_the_whole_utterance():
    utterance, machine, responder, speech_in = await paused("start the report")
    utterance.speech_started(NOW + 1.6, NOW + 1.6)
    speech_in.final = grown(speech_in.final, "and also the budget", NOW + 3.0)
    utterance.stopped(NOW + 3.0)
    await utterance.open_pause(NOW + 3.0 + TURNS.start_silence_s)
    assert [(text, end) for text, end, _ in responder.started] == [
        ("start the report", NOW + 1.0),
        ("start the report and also the budget", NOW + 3.0),
    ]


async def test_a_pause_with_no_new_words_sends_no_draft():
    utterance, _, responder, speech_in = await paused("start the report")
    utterance.speech_started(NOW + 1.6, NOW + 1.6)
    speech_in.final = speech_in.final.model_copy(update={"t_end": NOW + 3.0})
    utterance.stopped(NOW + 3.0)
    await utterance.open_pause(NOW + 3.0 + TURNS.start_silence_s)
    assert len(responder.started) == 1


async def test_drop_withdraws_the_provisional_turn():
    utterance, _, _, _ = await paused("start the report")
    utterance.drop()
    (withdrawn,) = BUS.of(TurnWithdrawn)
    assert withdrawn.utterance_id == "U-1"


async def test_a_pause_with_no_words_starts_nothing_and_drops_at_the_silent_close():
    utterance, machine, responder, speech_in = await paused("")
    assert responder.started == []
    utterance.advance(NOW + 1.0 + TURNS.silent_close_s)
    assert machine.state == "idle"
    assert speech_in.abandons == 1


async def test_the_transcript_starts_at_the_stop_and_the_pause_takes_it():
    utterance, _, responder, speech_in = tracker()
    utterance.speech_started(NOW, NOW)
    speech_in.final = final("what is the plan", NOW + 1.0)
    utterance.stopped(NOW + 1.0)
    await asyncio.sleep(0)
    assert speech_in.transcripts == 0
    utterance.start_transcript(NOW + 1.0)
    await asyncio.sleep(0)
    assert speech_in.transcripts == 1
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    assert speech_in.transcripts == 1
    assert [text for text, _, _ in responder.started] == ["what is the plan"]


async def test_a_resume_before_the_start_silence_discards_the_transcript():
    utterance, machine, responder, speech_in = tracker()
    utterance.speech_started(NOW, NOW)
    speech_in.final = final("what is", NOW + 1.0)
    utterance.stopped(NOW + 1.0)
    utterance.start_transcript(NOW + 1.0)
    await asyncio.sleep(0)
    utterance.speech_started(NOW + 1.2, NOW + 1.2)
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    assert machine.state == "user_speaking"
    assert responder.started == []
    speech_in.final = final("what is the plan", NOW + 2.0)
    utterance.stopped(NOW + 2.0)
    await utterance.open_pause(NOW + 2.0 + TURNS.start_silence_s)
    assert [text for text, _, _ in responder.started] == ["what is the plan"]


async def test_a_failed_transcript_task_falls_back_to_a_fresh_read():
    utterance, _, responder, speech_in = tracker()
    utterance.speech_started(NOW, NOW)
    reads = iter([RuntimeError("batch pass failed"), final("what is the plan", NOW + 1.0)])

    async def transcript() -> FinalTranscript:
        result = next(reads)
        if isinstance(result, Exception):
            raise result
        return result

    speech_in.transcript = transcript
    utterance.stopped(NOW + 1.0)
    utterance.start_transcript(NOW + 1.0)
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    assert [text for text, _, _ in responder.started] == ["what is the plan"]


async def test_the_reply_start_announces_the_provisional_turn_and_a_resume_withdraws_it():
    utterance, _, _, _ = await paused("what is the plan")
    (provisional,) = BUS.of(TurnProvisional)
    assert provisional.text == "what is the plan"
    utterance.speech_started(NOW + 3.0, NOW + 3.0)
    (withdrawn,) = BUS.of(TurnWithdrawn)
    assert withdrawn.utterance_id == provisional.utterance_id


def shifted(earlier: FinalTranscript, seconds: float, respelled: dict[str, str]) -> FinalTranscript:
    """Returns `earlier` re-transcribed: every word moved by `seconds`, some spelled again."""
    moved = [
        word.model_copy(
            update={
                "text": respelled.get(word.text, word.text),
                "start_ts": word.start_ts + seconds,
                "end_ts": word.end_ts + seconds,
            }
        )
        for word in earlier.words
    ]
    return earlier.model_copy(update={"words": moved, "text": " ".join(w.text for w in moved)})


async def test_re_transcribed_words_that_moved_in_time_count_as_the_words_sent():
    utterance, _, responder, speech_in = await paused("what did Jilbo write about night")
    utterance.speech_started(NOW + 1.6, NOW + 1.6)
    again = shifted(speech_in.final, 3.0, {"Jilbo": "Gilboa", "night": "Knightian"})
    speech_in.final = grown(again, "uncertainty and risk", NOW + 6.0)
    utterance.stopped(NOW + 6.0)
    await utterance.open_pause(NOW + 6.0 + TURNS.start_silence_s)
    assert [text for text, _, _ in responder.started] == [
        "what did Jilbo write about night",
        "what did Gilboa write about Knightian uncertainty and risk",
    ]


async def test_words_the_draft_missed_go_out_before_the_commit():
    utterance, _, responder, _ = await paused("start the report")
    responder.started[-1][2].mark_ready("words")
    utterance._final = grown(utterance._final, "and the budget", NOW + 2.0)
    assert utterance.advance(NOW + 1.5) is None
    assert [text for text, _, _ in responder.started] == [
        "start the report",
        "start the report and the budget",
    ]
