import asyncio
import time
from collections.abc import Awaitable, Callable, Coroutine
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

from loguru import logger

from jarvis.audio.name_gate import NameGate
from jarvis.bus import EventBus
from jarvis.config.audio_config import AudioConfig
from jarvis.config.turns_config import TurnsConfig
from jarvis.contracts import (
    Event,
    FinalTranscript,
    PartialTranscript,
    QueueNoted,
    ResponderPort,
    SpeechInputPort,
    SpeechOutputPort,
    SpeechStarted,
    SpeechStopped,
    StopRequested,
    TurnState,
    TurnView,
    TypedMode,
    UserTextSubmitted,
    VoiceBargeIn,
)
from jarvis.contracts.events.queue_noted import QueueNoteKind
from jarvis.contracts.literals import SPEAKING_STATES as SPEAKING
from jarvis.ids import new_id
from jarvis.memory.turn_log import TurnLog
from jarvis.turns.backchannel_guard import BackchannelGuard
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.final_words import line_of
from jarvis.turns.half_duplex import HalfDuplex
from jarvis.turns.notices import Notices
from jarvis.turns.queued_speech import QueuedItem, QueuedSpeech
from jarvis.turns.reply_task import ReplyTask
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import PAUSED, TurnStateMachine
from jarvis.turns.utterance_tracker import UtteranceTracker

if TYPE_CHECKING:
    from jarvis.brain.generation import Generation


class TurnController:
    """Who holds the floor: the owner, a draft of his words or a reply of Jarvis's.

    `run` follows the bus and ticks every `tick_ms`; the controller alone starts and stops
    replies, one `ReplyTask` at a time. At each pause the owner's utterance goes to the responder
    as a draft, and a reply commits it. Speech or a typed line heard during a reply is held for
    the next one, unless it is addressed to Jarvis or takes the floor, which stops the reply.
    Waiting `notices` get a reply of Jarvis's own on an idle tick. `typed` is the typed-mode flag,
    `muted` reads the microphone gate, `now` the clock and `sleep` the waits.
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
        gate: NameGate,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        muted: Callable[[], bool] = lambda: False,
    ):
        self._tick_s = config.tick_ms / 1000
        self._start_silence_s = config.start_silence_s
        self._transcript_lead_s = config.transcript_lead_s
        self._unsure = audio_config.unsure_confidence
        self._gate = gate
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
        self._held = QueuedSpeech()
        self._deferred = QueuedSpeech()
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

    async def run(self, opened: asyncio.Event):
        """Follows the bus and ticks every `tick_ms` from the moment `opened` is set.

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
        finally:
            if ticker is not None:
                ticker.cancel()
            keeper.cancel()
            subscription.close()

    async def barge_in(self):
        """Stops the reply by key, as a `StopRequested` does."""
        async with self._lock:
            await self._stop(self._now())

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
                await self._submit_text(event.text, now)
            case StopRequested():
                await self._stop(now)

    async def _on_speech_started(self, onset_ts: float, now: float):
        reply = self._reply
        if reply is not None and reply.unanswered and not self._speech_out.is_playing():
            logger.debug("Resumed before the answer began: state={}", self._machine.state)
            await self._stop_reply()
            self._utterance.begin(onset_ts)
            self._machine.enter("user_speaking", now)
            self._guard.clear()
            return
        state = self._machine.state
        if state == "interjecting" and not reply.sounded:
            await self._barge_in("voice", now, onset_ts)
            return
        speaking = state in SPEAKING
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
            await self._utterance.open_pause(self._now())

    async def _on_voice_barge_in(self, event: VoiceBargeIn, now: float):
        """Takes the turn at the onset of the voice heard over the playing reply."""
        if self._machine.state in SPEAKING and self._speech_out.is_playing():
            await self._take_turn(event.onset_ts, None, now)

    async def _settle_guard(self, now: float):
        if not self._guard.pending:
            return
        speaking = self._machine.state in SPEAKING
        if self._speech_out.is_playing():
            heard = self._guard.heard
            self._guard.clear()
            if speaking and heard.strip():
                await self._hold_speech()
            return
        verdict = self._guard.verdict(now)
        if verdict is None or (speaking and verdict == "speech"):
            return
        onset_ts, offset_ts, heard = self._guard.onset_ts, self._guard.offset_ts, self._guard.heard
        self._guard.clear()
        if verdict == "complete" and not heard.strip():
            logger.debug("Wordless sound left the turn with Jarvis: state={}", self._machine.state)
            self._speech_in.abandon()
            return
        await self._take_turn(onset_ts, offset_ts, now)

    async def _hold_speech(self):
        """Flushes the speech heard during the reply and holds it."""
        final = await self._speech_in.flush()
        if not final.text.strip():
            return
        count = len(final.text.split())
        logger.debug("Held speech: words={} state={}", count, self._machine.state)
        self._held.hold_voice(final)
        self._note("held_speech", f"Held {count} words for after the reply")

    async def _barge_in(
        self, source: Literal["key", "voice"], now: float, onset_ts: float | None = None
    ):
        """Takes the floor from the reply; does nothing outside the speaking states.

        A voice barge-in starts the owner's utterance at `onset_ts`, or at `now` when it is None.
        """
        if self._machine.state not in SPEAKING:
            return
        if self._machine.state != "interjecting" or self._reply.sounded:
            self._note("cut", f"Reply cut by {'the key' if source == 'key' else 'your voice'}")
        logger.debug("Barge-in: source={} state={} at={:.2f}", source, self._machine.state, now)
        if source == "voice":
            self._utterance.begin(now if onset_ts is None else onset_ts)
        await self._stop_reply()
        self._machine.enter("user_speaking" if source == "voice" else "idle", now)

    async def _stop_reply(self):
        reply, self._reply = self._reply, None
        await reply.stop()

    async def _take_turn(self, onset_ts: float, offset_ts: float | None, now: float):
        if self._machine.state in SPEAKING:
            await self._barge_in("voice", now, onset_ts)
        else:
            await self._utterance_started(onset_ts, now)
        if offset_ts is not None:
            self._stopped(offset_ts)

    async def _on_partial(self, event: PartialTranscript, now: float):
        if self._guard.pending:
            self._guard.hear(event.text)
            if (
                self._machine.state in SPEAKING
                and not self._speech_out.is_playing()
                and event.text.strip()
            ):
                logger.debug("Words heard with nothing playing: state={}", self._machine.state)
                onset_ts, offset_ts = self._guard.onset_ts, self._guard.offset_ts
                self._guard.clear()
                await self._take_turn(onset_ts, offset_ts, now)

    async def _tick_loop(self):
        while True:
            await self._sleep(self._tick_s)
            async with self._lock:
                await self._tick(self._now())

    async def _tick(self, now: float):
        state = self._machine.state
        if self._deferred.pending and state != "user_speaking" and state not in PAUSED:
            self._held.put_back(self._deferred.take())
        if self._reply is not None:
            self._reply.observe()
        await self._settle_guard(now)
        self._duplex.update(now)
        await self._utterance.open_pause(now)
        if self._machine.state in PAUSED and (committed := self._utterance.advance(now)):
            await self._commit(*committed, now)
        if self._machine.state != "idle":
            return
        if self._held.pending:
            if self._muted():
                self._spawn(self._write_held(now))
            else:
                await self._answer_lines(self._held.take(), now)
            return
        waiting = self._notices.due(now, self._responder.failing)
        if waiting:
            source = "agent_report" if any(n.kind == "agent" for n in waiting) else "interjection"
            conversation_id = await self._conversation(now)
            self._start_reply("interjecting", now, conversation_id, source=source)

    async def _stop(self, now: float):
        """Stops the reply by key and writes the held speech with no reply.

        System 1's generation is interrupted in every state; a paused utterance is dropped.
        """
        if self._machine.state in PAUSED:
            logger.debug("Key stop: state={} the utterance is dropped", self._machine.state)
            self._utterance.drop()
            self._speech_in.abandon()
            self._guard.clear()
            self._machine.enter("idle", now)
            await self._responder.stop(None)
            return
        if self._machine.state in SPEAKING:
            if self._machine.state == "interjecting" and not self._reply.sounded:
                self._notices.postpone(now)
            await self._barge_in("key", now)
        else:
            await self._responder.stop(None)
        if self._held.pending:
            self._spawn(self._write_held(now))

    async def _submit_text(self, text: str, now: float):
        if self._machine.state in PAUSED:
            logger.debug("Typed line waits for the spoken turn: state={}", self._machine.state)
            self._deferred.hold_text(text)
            return
        if self._machine.state in SPEAKING:
            if not self._gate.addresses(text):
                logger.debug("Held typed line: state={}", self._machine.state)
                self._held.hold_text(text)
                return
            await self._barge_in("key", now)
        await self._answer_lines([*self._held.take(), text], now)

    async def _commit(self, final: FinalTranscript, draft: "Generation", now: float):
        """Commits his paused turn: the reply to the transcript `final` releases its `draft`."""
        turn_id = new_id("T")
        logger.debug("Commit: turn={} utt={} at={:.2f}", turn_id, final.utterance_id, now)
        conversation_id = await self._conversation(now)
        self._speech_in.close(final)
        turn = self._recorder.user(conversation_id, final, now, turn_id, "confident")
        self._start_reply(
            "answer_speaking",
            now,
            conversation_id,
            turns=[turn],
            lines=[line_of(final, self._unsure)],
            draft=draft,
            last_word_end=final.words[-1].end_ts if final.words else final.t_end,
            resumable=draft.speech_waiting,
        )

    async def _answer_lines(self, items: list[QueuedItem], now: float):
        """Replies to typed lines and held speech, one user turn each, in one query."""
        conversation_id = await self._conversation(now)
        self._start_reply(
            "answer_speaking",
            now,
            conversation_id,
            turns=[self._recorder.user(conversation_id, item, now) for item in items],
            lines=[line_of(item, self._unsure) for item in items],
        )

    async def _write_held(self, now: float):
        """Writes the held speech as user turns with no reply; a failed write keeps it held."""
        items = self._held.take()
        try:
            conversation_id = await self._conversation(now)
            for item in items:
                await self._recorder.write(self._recorder.user(conversation_id, item, now))
        except Exception:
            logger.exception("Writing the held speech failed")
            self._held.put_back(items)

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

    def _note(self, kind: QueueNoteKind, text: str):
        self._bus.publish(QueueNoted(ts=self._now(), kind=kind, text=text))
