import asyncio
import time
from collections.abc import Awaitable, Callable, Coroutine
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

from loguru import logger

from jarvis.audio.streaming_transcriber import CHUNK_S
from jarvis.bus import EventBus
from jarvis.config.audio_config import AudioConfig
from jarvis.config.turns_config import TurnsConfig
from jarvis.contracts import (
    Event,
    FinalTranscript,
    PartialTranscript,
    ResponderPort,
    SpeechInputPort,
    SpeechOutputPort,
    SpeechStarted,
    SpeechStopped,
    StopRequested,
    TurnRecord,
    TurnState,
    TurnView,
    TypedMode,
    UserTextSubmitted,
    VoiceBargeIn,
)
from jarvis.contracts.literals import SPEAKING_STATES as SPEAKING
from jarvis.ids import new_id
from jarvis.memory.turn_log import TurnLog
from jarvis.turns.backchannel_guard import BackchannelGuard
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.final_words import line_of
from jarvis.turns.half_duplex import HalfDuplex
from jarvis.turns.notices import Notices
from jarvis.turns.reply_task import ReplyTask
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import PAUSED, TurnStateMachine
from jarvis.turns.utterance_tracker import UtteranceTracker

if TYPE_CHECKING:
    from jarvis.brain.generation import Generation

TICK_S = 0.1
"""The beat of the turn loop, in seconds."""

TRANSCRIPT_LEAD_S = 0.15
"""How long after the VAD stop the utterance is transcribed, in seconds."""

UNSURE_CONFIDENCE = 0.5
"""The token confidence of Parakeet below which a word is named to System 1 as poorly heard."""


class TurnController:
    """Who holds the floor: the owner, a draft of his words or a reply of Jarvis's.

    `run` follows the bus and ticks every `TICK_S`; the controller alone starts and stops
    replies, one `ReplyTask` at a time. At each pause the owner's utterance goes to the responder
    as a draft, and a reply commits it. A sound holds a reply and a word takes the floor: a sound
    of his heard while a reply is silent holds its sound until it proves words or none. A typed
    line ends his turn: it stops a reply and is answered with the words he has said, at his next
    pause while he is saying them. Waiting `notices` get a reply of Jarvis's own on an idle tick.
    `typed` is the typed-mode flag, `muted` reads the microphone gate, `now` the clock and `sleep`
    the waits.
    """

    def __init__(
        self,
        config: TurnsConfig,
        audio_config: AudioConfig,
        bus: EventBus,
        speech_in: SpeechInputPort | None,
        speech_out: SpeechOutputPort,
        typed: TypedMode,
        responder: ResponderPort,
        notices: Notices,
        turns: TurnLog,
        clock: ConversationClock,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        muted: Callable[[], bool] = lambda: False,
    ):
        self._tick_s = TICK_S
        self._start_silence_s = config.start_silence_s
        self._transcript_lead_s = TRANSCRIPT_LEAD_S
        self._silent_close_s = config.silent_close_s
        self._unsure = UNSURE_CONFIDENCE
        self._first_words_s = CHUNK_S
        self._muted = muted
        self._bus = bus
        self._speech_in = speech_in
        self._speech_out = speech_out
        self._responder = responder
        self._notices = notices
        self._clock = clock
        self._now = now
        self._sleep = sleep
        self._tasks: set[asyncio.Task[None]] = set()
        self._lock = asyncio.Lock()
        self._waiting: list[UserTextSubmitted] = []
        self._guard = BackchannelGuard(config)
        self._duplex = HalfDuplex(audio_config, speech_in, speech_out)
        self._machine = TurnStateMachine(bus)
        channel: Literal["voice", "text"] = "text" if speech_in is None else "voice"
        self._recorder = TurnRecorder(turns, bus, clock, channel, now)
        self._utterance = UtteranceTracker(
            config,
            self._machine,
            responder,
            self._unsure,
            speech_in,
            bus=bus,
            now=now,
        )
        self._reply: ReplyTask | None = None
        self._new_reply = partial(
            ReplyTask,
            speech_out,
            responder,
            self._recorder,
            notices,
            typed,
            now,
            self._finished,
        )

    @property
    def state(self) -> TurnState:
        """The current turn state."""
        return self._machine.state

    @property
    def view(self) -> TurnView:
        """The current state for display."""
        return TurnView(state=self._machine.state)

    @property
    def idle(self) -> bool:
        """Whether the floor is free and every typed line is answered."""
        return self._machine.state == "idle" and not self._waiting

    async def run(self, opened: asyncio.Event):
        """Follows the bus and ticks every `TICK_S` from the moment `opened` is set.

        The subscription opens at once, so the events published before `opened`, a typed line
        among them, wait in it. Runs until cancelled.
        """
        subscription = self._bus.subscribe(
            SpeechStarted,
            SpeechStopped,
            VoiceBargeIn,
            PartialTranscript,
            UserTextSubmitted,
            StopRequested,
        )
        ticker = None
        keeper = asyncio.create_task(self._notices.run())
        try:
            await opened.wait()
            ticker = asyncio.create_task(self._tick_loop())
            async for event in subscription:
                async with self._lock:
                    await self._handle(event, self._now())
                    self._hold_reply()
        finally:
            self._hold(False)
            if ticker is not None:
                ticker.cancel()
            keeper.cancel()
            subscription.close()

    async def barge_in(self):
        """Stops the reply by key, as a `StopRequested` does."""
        async with self._lock:
            await self._stop(self._now())
            self._hold_reply()

    async def drop_utterance(self):
        """Drops the user's utterance and returns to `idle`; does nothing in the other states.

        The utterance's words stay uncommitted and leave System 1's session.
        """
        async with self._lock:
            state = self._machine.state
            if state != "user_speaking" and state not in PAUSED:
                return
            logger.debug("Utterance dropped: state={}", state)
            self._utterance.drop()
            self._speech_in.abandon()
            self._guard.clear()
            self._machine.enter("idle", self._now())

    def final_carries_stop(self) -> bool:
        """Returns whether a speech stop now takes its turn text from the batch final.

        The stop starts the transcript of the user's utterance in `user_speaking` with no
        backchannel verdict pending, so the final alone carries the stop's words.
        """
        return not self._guard.pending and self._machine.state == "user_speaking"

    async def _handle(self, event: Event, now: float):
        match event:
            case SpeechStarted():
                await self._on_speech_started(event.onset_ts, now)
            case SpeechStopped():
                self._on_speech_stopped(event.offset_ts)
            case VoiceBargeIn():
                await self._on_voice_barge_in(event, now)
            case PartialTranscript():
                await self._on_partial(event, now)
            case UserTextSubmitted():
                await self._submit_text(event, now)
            case StopRequested():
                await self._stop(now)

    async def _on_speech_started(self, onset_ts: float, now: float):
        speaking = self._machine.state in SPEAKING
        if speaking:
            self._hold(True)
        if self._guard.pending or (speaking and not self._speech_out.is_playing()):
            self._guard.started(onset_ts)
        elif not speaking:
            await self._utterance_started(onset_ts, now)

    async def _utterance_started(self, onset_ts: float, now: float):
        if self._machine.state in PAUSED:
            await self._conversation(now)
        self._utterance.speech_started(onset_ts, now)

    def _on_speech_stopped(self, offset_ts: float):
        if self._guard.pending:
            self._guard.stopped(offset_ts)
        else:
            self._stopped(offset_ts)

    def _stopped(self, offset_ts: float):
        """Records the VAD stop and arms its transcript and its pause."""
        self._utterance.stopped(offset_ts)
        self._spawn(self._open_pause_at(offset_ts))

    async def _open_pause_at(self, stop_ts: float):
        await self._sleep(max(0.0, stop_ts + self._transcript_lead_s - self._now()))
        async with self._lock:
            self._utterance.start_transcript(stop_ts)
        await self._sleep(max(0.0, stop_ts + self._start_silence_s - self._now()))
        async with self._lock:
            await self._open_pause(self._now())
            self._hold_reply()

    async def _open_pause(self, now: float):
        """Opens his pause when it is due, and ends his turn once the waiting lines can go."""
        await self._utterance.open_pause(now, draft=not self._waiting)
        if self._waiting:
            await self._end_turn(now)

    async def _on_voice_barge_in(self, event: VoiceBargeIn, now: float):
        """Takes the turn at the onset of the voice heard over the playing reply."""
        if self._speech_out.is_playing():
            await self._barge_in("voice", now, event.onset_ts)

    async def _settle_guard(self, now: float):
        """Acts on the verdict of a sound of his, once it has one.

        While a reply runs, a sound past `backchannel_ms` waits for its words up to
        `silent_close_s` and then counts as complete.
        """
        if not self._guard.pending:
            return
        if self._muted():
            self._guard.clear()
            return
        verdict = self._guard.verdict(now)
        if verdict is None:
            return
        if self._machine.state in SPEAKING and verdict == "speech":
            if now - self._guard.onset_ts < self._silent_close_s:
                return
            verdict = "complete"
        if verdict == "complete" and not self._guard.heard.strip():
            logger.debug("Wordless sound left the turn with Jarvis: state={}", self._machine.state)
            self._guard.clear()
            self._speech_in.abandon()
            return
        await self._take_floor(now)

    async def _take_floor(self, now: float):
        """Makes the sound under the guard his utterance, stopping a reply."""
        guard = self._guard
        onset_ts, offset_ts = guard.onset_ts, guard.offset_ts
        guard.clear()
        if self._machine.state in SPEAKING:
            await self._barge_in("voice", now, onset_ts)
        else:
            await self._utterance_started(onset_ts, now)
        if offset_ts is not None:
            self._stopped(offset_ts)

    def _hold_reply(self):
        """Holds the reply's sound and next tool call while a sound of his awaits its verdict."""
        self._hold(self._guard.pending and self._machine.state in SPEAKING)

    def _hold(self, held: bool):
        """Holds the speech output and the responder's tool calls, or releases both."""
        self._speech_out.hold(held)
        self._responder.hold(held)

    async def _barge_in(
        self, source: Literal["key", "voice"], now: float, onset_ts: float | None = None
    ):
        """Takes the floor from the reply; does nothing outside the speaking states.

        A voice barge-in starts the owner's utterance at `onset_ts`, or at `now` when it is None.
        """
        if self._machine.state not in SPEAKING:
            return
        logger.debug("Barge-in: source={} state={} at={:.2f}", source, self._machine.state, now)
        if source == "voice":
            self._utterance.begin(now if onset_ts is None else onset_ts)
        reply, self._reply = self._reply, None
        await reply.stop()
        self._machine.enter("user_speaking" if source == "voice" else "idle", now)

    async def _on_partial(self, event: PartialTranscript, now: float):
        if self._guard.pending:
            self._guard.hear(event.text)
            if not event.text.strip():
                return
            logger.debug("Words take the floor: state={}", self._machine.state)
            await self._take_floor(now)
        self._utterance.hear(event)

    async def _tick_loop(self):
        while True:
            await self._sleep(self._tick_s)
            async with self._lock:
                await self._tick(self._now())
                self._hold_reply()

    async def _tick(self, now: float):
        await self._settle_guard(now)
        self._duplex.update(now)
        await self._open_pause(now)
        if self._machine.state in PAUSED and (committed := self._utterance.advance(now)):
            await self._commit(*committed, now=now)
        if self._machine.state != "idle" or self._guard.pending:
            return
        waiting = self._notices.due(now, self._responder.failing)
        if waiting:
            source = "agent_report" if any(n.kind == "agent" for n in waiting) else "interjection"
            conversation_id = await self._conversation(now)
            self._start_reply("interjecting", now, conversation_id, source=source)

    async def _stop(self, now: float):
        """Stops the reply by key.

        System 1's generation is interrupted in every state; a paused utterance is dropped.
        """
        if self._machine.state in PAUSED:
            logger.debug("Key stop: state={} the utterance is dropped", self._machine.state)
            self._utterance.drop()
            self._speech_in.abandon()
            self._guard.clear()
            self._machine.enter("idle", now)
            await self._responder.stop()
            return
        if self._machine.state in SPEAKING:
            if self._machine.state == "interjecting" and not self._speech_out.audio_started():
                self._notices.postpone(now)
            await self._barge_in("key", now)
        else:
            await self._responder.stop()

    async def _submit_text(self, line: UserTextSubmitted, now: float):
        """Stops the reply and ends his turn with `line`."""
        await self._barge_in("key", now)
        self._waiting.append(line)
        await self._end_turn(now)

    async def _end_turn(self, now: float):
        """Answers the waiting lines, with the words of his turn when he has said some.

        While he is saying words, or a stop of his awaits its transcript, the lines wait for the
        pause. A sound under way counts as wordless once it has run one transcription chunk with
        no words. A sound without words goes to the guard, and the lines are answered at once.
        """
        state = self._machine.state
        if state == "user_speaking" and (
            self._utterance.words
            or self._utterance.stop_ts is not None
            or now - self._utterance.start_ts < self._first_words_s
        ):
            return
        if state in PAUSED and (final := self._utterance.take()):
            await self._commit(final, None, now=now)
            return
        if state == "user_speaking" or state in PAUSED:
            self._guard.started(self._utterance.start_ts)
            if self._utterance.stop_ts is not None:
                self._guard.stopped(self._utterance.stop_ts)
        await self._answer_lines(now)

    def _take_waiting(self) -> list[UserTextSubmitted]:
        lines, self._waiting = self._waiting, []
        return lines

    async def _commit(self, final: FinalTranscript, draft: "Generation | None", *, now: float):
        """Commits his turn: the reply to the transcript `final` releases its `draft`.

        Lines typed meanwhile follow his spoken words in one query of their own, which replaces
        the draft.
        """
        turn_id = new_id("T")
        logger.debug("Commit: turn={} utt={} at={:.2f}", turn_id, final.utterance_id, now)
        conversation_id = await self._conversation(now)
        self._speech_in.close(final)
        turn = self._recorder.user(conversation_id, final, now, turn_id, "confident")
        typed = self._take_waiting()
        self._start_reply(
            "answer_speaking",
            now,
            conversation_id,
            turns=[turn, *(self._typed_turn(conversation_id, line, now) for line in typed)],
            lines=[line_of(item, self._unsure) for item in (final, *(t.text for t in typed))],
            draft=draft,
            last_word_end=final.words[-1].end_ts if final.words else final.t_end,
        )

    def _typed_turn(self, conversation_id: str, line: UserTextSubmitted, now: float) -> TurnRecord:
        return self._recorder.user(conversation_id, line.text, now, line_id=line.utterance_id)

    async def _answer_lines(self, now: float):
        """Replies to the waiting typed lines, one user turn each, in one query."""
        lines = self._take_waiting()
        conversation_id = await self._conversation(now)
        self._start_reply(
            "answer_speaking",
            now,
            conversation_id,
            turns=[self._typed_turn(conversation_id, line, now) for line in lines],
            lines=[line_of(line.text, self._unsure) for line in lines],
        )

    async def _conversation(self, now: float) -> str:
        """Returns the id of the conversation at `now`, which a failed write leaves usable."""
        try:
            return await self._clock.touch(now)
        except Exception:
            logger.exception("Opening the conversation failed")
            return self._clock.conversation_id

    def _start_reply(self, state: TurnState, now: float, conversation_id: str, **answers: Any):
        self._machine.enter(state, now)
        self._reply = self._new_reply(conversation_id, **answers)
        self._spawn(self._reply.run())

    def _finished(self, reply: ReplyTask):
        if self._reply is reply:
            self._reply = None
            self._machine.enter("idle", self._now())

    def _spawn(self, coroutine: Coroutine[Any, Any, None]):
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
