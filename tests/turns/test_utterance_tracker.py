import asyncio
import math
from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.contracts import FinalTranscript, TurnProvisional, TurnWithdrawn
from jarvis.turns.final_slice import time_at
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.turn_state_machine import TurnStateMachine
from jarvis.turns.utterance_tracker import UtteranceTracker
from tests.fakes.owner import owner
from tests.turns.fakes import (
    FakePeople,
    FakeReply,
    FakeSpeechInput,
    RecordingBus,
    spoken,
    tokens,
    words,
)

TURNS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").turns
NOW = 1_000_000.0


class Pause:
    """Pause recorder that records each opened and closed pause and the answers begun."""

    def __init__(self):
        self.opened: list[float] = []
        self.closed: list[tuple[object, ...]] = []
        self.answers = 0

    def open(self, started_ts: float):
        """Records `started_ts`."""
        self.opened.append(started_ts)

    async def close(self, *args: object):
        """Records the call."""
        self.closed.append(args)

    def answered(self):
        """Counts the call."""
        self.answers += 1


class Commits:
    """Commit sequence recording each commit and each act turn it was asked to write."""

    def __init__(self):
        self.commits: list[tuple[str, float, float | None, str]] = []
        self.since: list[tuple[float, str | None]] = []
        self.acts: list[tuple[str, str, float]] = []

    async def commit(
        self,
        mode: str,
        now: float,
        speech_end_ts: float | None,
        final: FinalTranscript,
        since_ts: float,
        act_turn: str | None,
    ):
        """Records the commit."""
        self.commits.append((mode, now, speech_end_ts, final.text))
        self.since.append((since_ts, act_turn))

    async def act(self, turn_id: str, final: FinalTranscript, since_ts: float):
        """Records the act turn."""
        self.acts.append((turn_id, final.text, since_ts))


class Responder:
    """Responder recording each piece it hears and the reply it returns for it."""

    def __init__(self):
        self.started: list[tuple[str, float, FakeReply]] = []
        self.acts: list = []

    def listen(self, heard, utterance_id: str, audio_end_ts: float, on_act):
        """Records the piece and returns a reply that waits for the test."""
        reply = FakeReply()
        self.started.append((spoken(heard), audio_end_ts, reply))
        self.acts.append(on_act)
        future = asyncio.get_running_loop().create_future()
        future.set_result(reply)
        return future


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


Parts = tuple[UtteranceTracker, TurnStateMachine, Pause, Commits, Responder, FakeSpeechInput]
BUS = RecordingBus()


class Transcribing:
    """Transcription mode that is on, records each piece and wakes on `Jarvis,`."""

    on = True

    def __init__(self):
        self.pasted: list[str] = []

    def take(self, words: FinalTranscript) -> int | None:
        """Records a pasted piece, or pastes the words before `Jarvis,` and returns its index."""
        texts = [word.text for word in words.words]
        if "Jarvis," in texts:
            index = texts.index("Jarvis,")
            if index:
                self.pasted.append(" ".join(texts[:index]))
            self.on = False
            return index
        self.pasted.append(words.text)
        return None


def tracker(transcription: Transcribing | None = None) -> Parts:
    machine = TurnStateMachine(RecordingBus(), NOW, lambda: None)
    pause, commits, responder = Pause(), Commits(), Responder()
    speech_in = FakeSpeechInput()
    utterance = UtteranceTracker(
        TURNS,
        machine,
        pause,
        commits,
        responder,
        SpeakerRuns(FakePeople(), owner()),
        speech_in,
        task_started=lambda: None,
        bus=BUS,
        now=lambda: NOW,
        transcription=transcription,
    )
    BUS.events.clear()
    return utterance, machine, pause, commits, responder, speech_in


async def paused(
    text: str = "what is the plan", transcription: Transcribing | None = None
) -> Parts:
    utterance, machine, pause, commits, responder, speech_in = tracker(transcription)
    await utterance.speech_started(NOW, NOW)
    utterance.stopped(NOW + 1.0)
    speech_in.final = final(text, NOW + 1.0)
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    return utterance, machine, pause, commits, responder, speech_in


async def test_the_pause_opens_after_the_start_silence_and_starts_the_reply_on_the_transcript():
    utterance, machine, pause, _, responder, speech_in = tracker()
    await utterance.speech_started(NOW, NOW)
    utterance.stopped(NOW + 1.0)
    speech_in.final = final("what is the plan", NOW + 1.0)
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s - 0.05)
    assert machine.state == "user_speaking"
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    assert machine.state == "user_paused"
    assert pause.opened == [NOW + 1.0]
    assert [(text, end) for text, end, _ in responder.started] == [
        ("what is the plan", NOW + 1.0)
    ]


async def test_a_ready_reply_commits_on_the_transcript_it_started_on():
    utterance, machine, pause, commits, responder, _ = await paused()
    now = NOW + 1.5
    await utterance.advance(now)
    assert commits.commits == []
    responder.started[-1][2].mark_ready("words")
    await utterance.advance(now)
    assert commits.commits == [("confident", now, NOW + 1.0, "what is the plan")]
    assert commits.since == [(-math.inf, None)]
    assert pause.answers == 0


async def test_a_tool_reply_keeps_the_utterance_open_until_speech_waits():
    utterance, machine, pause, commits, responder, _ = await paused()
    responder.started[-1][2].mark_ready("tool")
    await utterance.advance(NOW + 1.5)
    assert machine.state == "user_thinking"
    assert commits.commits == []
    reply = responder.started[-1][2]
    reply.speech_waiting = True
    await utterance.advance(NOW + 1.6)
    assert len(commits.commits) == 1
    assert pause.answers == 0


async def test_a_reply_of_nothing_holds_the_utterance_open_until_the_silent_close():
    utterance, machine, pause, commits, responder, _ = await paused()
    responder.started[-1][2].mark_ready("nothing")
    await utterance.advance(NOW + 1.5)
    assert machine.state == "user_thinking"
    assert commits.commits == []
    await utterance.advance(NOW + 1.0 + TURNS.silent_close_s)
    assert len(commits.commits) == 1
    assert pause.answers == 1


async def test_speech_in_a_pause_closes_the_pause_as_resumed_and_the_generation_runs_on():
    utterance, machine, pause, commits, responder, _ = await paused()
    await utterance.speech_started(NOW + 1.6, NOW + 1.6)
    assert machine.state == "user_speaking"
    assert pause.closed == [(NOW + 1.6, "resume", None, None, "user_resumed")]
    assert len(BUS.of(TurnWithdrawn)) == 1


async def test_a_second_pause_sends_only_the_words_said_since_the_first():
    utterance, machine, _, _, responder, speech_in = await paused("start the report")
    await utterance.speech_started(NOW + 1.6, NOW + 1.6)
    speech_in.final = grown(speech_in.final, "and also the budget", NOW + 3.0)
    utterance.stopped(NOW + 3.0)
    await utterance.open_pause(NOW + 3.0 + TURNS.start_silence_s)
    assert [(text, end) for text, end, _ in responder.started] == [
        ("start the report", NOW + 1.0),
        ("and also the budget", NOW + 3.0),
    ]


async def test_a_pause_with_no_new_words_sends_no_piece():
    utterance, _, _, _, responder, speech_in = await paused("start the report")
    await utterance.speech_started(NOW + 1.6, NOW + 1.6)
    speech_in.final = speech_in.final.model_copy(update={"t_end": NOW + 3.0})
    utterance.stopped(NOW + 3.0)
    await utterance.open_pause(NOW + 3.0 + TURNS.start_silence_s)
    assert len(responder.started) == 1


async def test_an_act_writes_the_words_sent_so_far_as_their_own_turn():
    utterance, _, _, commits, responder, speech_in = await paused("start the report")
    first = responder.acts[-1]()
    await asyncio.sleep(0)
    assert first is not None
    assert commits.acts == [(first, "start the report", -math.inf)]
    assert responder.acts[-1]() == first
    await utterance.speech_started(NOW + 1.6, NOW + 1.6)
    speech_in.final = grown(speech_in.final, "and also the budget", NOW + 3.0)
    utterance.stopped(NOW + 3.0)
    await utterance.open_pause(NOW + 3.0 + TURNS.start_silence_s)
    second = responder.acts[-1]()
    await asyncio.sleep(0)
    assert second not in (None, first)
    assert commits.acts[-1][1:] == (
        "start the report and also the budget",
        time_at(speech_in.final, 3),
    )
    responder.started[-1][2].mark_ready("words")
    await utterance.advance(NOW + 3.5)
    assert commits.since == [(math.inf, second)]
    assert responder.acts[-1]() is None


async def test_drop_withdraws_the_provisional_turn():
    utterance, _, _, _, _, _ = await paused("start the report")
    utterance.drop()
    (withdrawn,) = BUS.of(TurnWithdrawn)
    assert withdrawn.utterance_id == "U-1"


async def test_a_pause_with_no_words_starts_nothing_and_drops_at_the_silent_close():
    utterance, machine, _, commits, responder, speech_in = await paused("")
    assert responder.started == []
    await utterance.advance(NOW + 1.0 + TURNS.silent_close_s)
    assert machine.state == "idle"
    assert speech_in.abandons == 1
    assert commits.commits == []


async def test_the_transcript_starts_at_the_stop_and_the_pause_takes_it():
    utterance, _, _, _, responder, speech_in = tracker()
    await utterance.speech_started(NOW, NOW)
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
    utterance, machine, _, _, responder, speech_in = tracker()
    await utterance.speech_started(NOW, NOW)
    speech_in.final = final("what is", NOW + 1.0)
    utterance.stopped(NOW + 1.0)
    utterance.start_transcript(NOW + 1.0)
    await asyncio.sleep(0)
    await utterance.speech_started(NOW + 1.2, NOW + 1.2)
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    assert machine.state == "user_speaking"
    assert responder.started == []
    speech_in.final = final("what is the plan", NOW + 2.0)
    utterance.stopped(NOW + 2.0)
    await utterance.open_pause(NOW + 2.0 + TURNS.start_silence_s)
    assert [text for text, _, _ in responder.started] == ["what is the plan"]


async def test_a_failed_transcript_task_falls_back_to_a_fresh_read():
    utterance, _, _, _, responder, speech_in = tracker()
    await utterance.speech_started(NOW, NOW)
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
    utterance, _, _, _, _, _ = await paused("what is the plan")
    (provisional,) = BUS.of(TurnProvisional)
    assert provisional.text == "what is the plan"
    await utterance.speech_started(NOW + 3.0, NOW + 3.0)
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


async def test_re_transcribed_words_that_moved_in_time_are_sent_once():
    utterance, _, _, _, responder, speech_in = await paused("what did Jilbo write about night")
    await utterance.speech_started(NOW + 1.6, NOW + 1.6)
    again = shifted(speech_in.final, 3.0, {"Jilbo": "Gilboa", "night": "Knightian"})
    speech_in.final = grown(again, "uncertainty and risk", NOW + 6.0)
    utterance.stopped(NOW + 6.0)
    await utterance.open_pause(NOW + 6.0 + TURNS.start_silence_s)
    assert [text for text, _, _ in responder.started] == [
        "what did Jilbo write about night",
        "uncertainty and risk",
    ]


async def test_words_of_the_transcript_the_pieces_missed_go_out_before_the_commit():
    utterance, machine, _, commits, responder, speech_in = await paused("start the report")
    responder.started[-1][2].mark_ready("words")
    utterance._final = grown(utterance._final, "and the budget", NOW + 2.0)
    await utterance.advance(NOW + 1.5)
    assert [text for text, _, _ in responder.started] == ["start the report", "and the budget"]
    assert commits.commits == []


async def test_transcription_takes_each_piece_in_place_of_the_responder():
    transcription = Transcribing()
    await paused("the first sentence.", transcription)
    assert transcription.pasted == ["the first sentence."]
    assert BUS.of(TurnProvisional) == []


async def test_a_pause_of_1_2_s_pastes_both_sentences():
    transcription = Transcribing()
    utterance, _, _, _, responder, speech_in = await paused("One sentence.", transcription)
    await utterance.speech_started(NOW + 2.2, NOW + 2.2)
    speech_in.final = grown(speech_in.final, "And another.", NOW + 3.5)
    utterance.stopped(NOW + 3.5)
    await utterance.open_pause(NOW + 3.5 + TURNS.start_silence_s)
    assert transcription.pasted == ["One sentence.", "And another."]
    assert responder.started == []


async def test_a_dictation_longer_than_20_s_with_no_pause_pastes_every_word_once():
    transcription = Transcribing()
    said = " ".join(f"word{index}" for index in range(80))
    utterance, machine, _, _, responder, speech_in = tracker(transcription)
    await utterance.speech_started(NOW - 25.0, NOW - 25.0)
    utterance.stopped(NOW)
    speech_in.final = final(said, NOW)
    await utterance.open_pause(NOW + TURNS.start_silence_s)
    speech_in.final = grown(speech_in.final, "and the tail.", NOW + 0.5)
    await utterance.advance(NOW + TURNS.silent_close_s)
    pasted = " ".join(transcription.pasted).split()
    assert pasted == [*said.split(), "and", "the", "tail."]
    assert machine.state == "idle"
    assert responder.started == []


async def test_a_piece_with_the_name_goes_to_the_responder_and_starts_his_turn():
    transcription = Transcribing()
    utterance, _, _, _, responder, speech_in = await paused("Dear Anna,", transcription)
    await utterance.speech_started(NOW + 1.6, NOW + 1.6)
    speech_in.final = grown(speech_in.final, "Jarvis, fix that.", NOW + 3.0)
    utterance.stopped(NOW + 3.0)
    await utterance.open_pause(NOW + 3.0 + TURNS.start_silence_s)
    assert transcription.pasted == ["Dear Anna,"]
    assert [text for text, _, _ in responder.started] == ["Jarvis, fix that."]
    assert BUS.of(TurnProvisional)[-1].text == "Jarvis, fix that."


async def test_the_words_before_the_name_paste_and_the_rest_goes_to_the_responder():
    transcription = Transcribing()
    _, _, _, _, responder, _ = await paused("Best regards. Jarvis, send it.", transcription)
    assert transcription.pasted == ["Best regards."]
    assert [text for text, _, _ in responder.started] == ["Jarvis, send it."]


async def test_ending_the_mode_mid_utterance_pastes_the_remainder():
    transcription = Transcribing()
    utterance, _, _, _, responder, speech_in = await paused("One sentence.", transcription)
    await utterance.speech_started(NOW + 1.6, NOW + 1.6)
    transcription.on = False
    speech_in.final = grown(speech_in.final, "and the rest", NOW + 2.5)
    await utterance.flush_transcribed()
    assert transcription.pasted == ["One sentence.", "and the rest"]
    assert responder.started == []


async def test_a_key_during_the_transcript_read_keeps_the_pauses_destination():
    transcription = Transcribing()
    utterance, _, _, _, responder, speech_in = tracker(transcription)
    await utterance.speech_started(NOW, NOW)
    utterance.stopped(NOW + 1.0)
    speech_in.final = final("still dictated here", NOW + 1.0)
    read = speech_in.transcript

    async def keyed():
        transcription.on = False
        return await read()

    speech_in.transcript = keyed
    await utterance.open_pause(NOW + 1.0 + TURNS.start_silence_s)
    assert transcription.pasted == ["still dictated here"]
    assert responder.started == []
