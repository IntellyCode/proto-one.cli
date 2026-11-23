import asyncio
import time
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any, Literal

from loguru import logger

from jarvis.audio.name_gate import NameGate
from jarvis.audio.transcription import Transcription
from jarvis.bus import EventBus
from jarvis.config.audio_config import AudioConfig
from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.config.turns_config import TurnsConfig
from jarvis.contracts import (
    Event,
    FaceSourcePort,
    Injection,
    PartialTranscript,
    PresenceRollup,
    ProposalOutcome,
    QueueNoted,
    ResponderPort,
    SessionBridgeFault,
    SessionFinished,
    SpeechInputPort,
    SpeechOutputPort,
    SpeechProposal,
    SpeechStarted,
    SpeechStopped,
    StopRequested,
    Thought,
    ThoughtFate,
    ThoughtPassed,
    ThoughtPort,
    ThoughtResolved,
    TurnState,
    TurnView,
    TypedMode,
    UserTextSubmitted,
    VoiceBargeIn,
    WorkerEvent,
    WorkerNotice,
)
from jarvis.contracts.events.queue_noted import QueueNoteKind
from jarvis.memory.pause_log import PauseLog
from jarvis.memory.proposal_store import ProposalStore
from jarvis.memory.turn_log import TurnLog
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.signals.thought_lines import second_thought, speech_cut
from jarvis.turns.backchannel_guard import BackchannelGuard
from jarvis.turns.commit_sequence import CommitSequence
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.half_duplex import HalfDuplex
from jarvis.turns.interjection import Interjection
from jarvis.turns.interruption import Interruption
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.proposal_queue import ProposalQueue
from jarvis.turns.queued_speech import QueuedSpeech
from jarvis.turns.reply_runner import ReplyRunner
from jarvis.turns.riders import Rider, Riders
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.turn_recorder import TurnRecorder
from jarvis.turns.turn_state_machine import PAUSED, SPEAKING, TurnStateMachine
from jarvis.turns.utterance_tracker import UtteranceTracker


class TurnController:
    """System 1: the turn state machine, the start of each reply and the proactive-speech gate.

    The controller follows the bus and ticks every `tick_ms`, one event or tick at a time, and is
    the only caller of the speech output's `say()` and `stop()`. The utterance tracker opens and
    decides each pause, the commit sequence answers committed and typed turns, the interruption
    handles resumes and barge-ins, and the proposal queue and the interjection carry proactive
    speech, retried on every idle tick. The tracker sends the words of each pause to System 1 as
    a piece and commits the turn once a speech sentence waits in the reply. `runs` reads the
    speakers of the utterance for the tracker and the commit sequence. `typed` is the typed-mode
    flag the commit sequence sets.
    `presented` hears the id of each worker question System 1 spoke, with the id and start of the
    turn that spoke it. `unpresented` hears the id of each worker question whose delivery went
    unheard. `ended` names the approval questions whose action left the gate; their waiting
    proposals expire.
    Results and notices that arrive while the owner speaks or pauses wait and ride with his next
    query through `riders`, so System 1 reads each once. A speech start while an interjection
    runs, before its first audio, holds it: the interjection is cut, the owner's utterance starts
    at the onset, and System 1 learns its reply stayed unheard when its query reached the
    session; an interjection held before that waits for the room again. Whether an interjection
    sounded is read from its first audio and kept until it ends. A held interjection whose
    query reached the session is raised again in the quiet after the owner's utterance, as a
    delivery of its catch-up line alone, unless the owner's turn starts a reply first.
    A `second` thought of `ThoughtPassed` reaches System 1 at once only while a reply is live: it
    steers the reply while the responder generates and waits while the reply's stream is open with
    nothing generating. While the owner speaks or pauses, and while Jarvis listens or idles, it
    rides with the owner's next query.
    With `cut_in`, a second thought
    that arrives while an utterance is open, playing or between clauses, stops it at the next word
    and carries the words that played into the injection. Each tick routes the waiting thoughts
    again. The reply that carried a thought reports its fate, and the controller publishes the fate
    of each thought it delivered as `ThoughtResolved` or puts the thought back. Worker events of
    System 1's tasks become proposals; a result or failure the owner asked to hear later stays with
    the pool until it is read, and a result with no speech, which the owner sees for himself,
    proposes nothing. A worker's question becomes a proposal for System 1, and the
    questions and results of a round the owner started stay with the owner.
    A speech start after a commit and before the answer's first audio yields the floor and
    continues the owner's turn. A later speech start while nothing plays in a speaking state, as
    while the mind thinks, takes the floor at its first partial transcript with a word, or at the
    guard's settle when it heard words; a name that addresses Jarvis by the wake rule takes it
    from the name's sentence, and a wordless sound is dropped. Speech that stops and settles
    while the reply plays is flushed and held, with its speaker runs, and playback that begins
    with words heard holds them the same way. Once the reply has ended, the guard's speech is the
    start of an utterance. A typed line in a speaking state that addresses Jarvis by `gate`'s
    rule cuts the reply and is answered; every other typed line is held. While the owner pauses,
    every typed line waits for the spoken turn's reply and is then held. A key stop interrupts
    System 1's generation in every state, cuts the reply in the speaking states and drops the
    utterance in the paused states; workers keep running. The next
    reply takes everything held; an idle tick with
    speech held replies to it, and writes it with no reply while `muted` holds. While
    `transcription` is on, the utterance tracker hands each piece to it. A key stop
    writes the held speech with no reply. Each held speech, cut reply, held item and task started
    from a tool call held at a pause publishes a `QueueNoted` for the screen. Time comes from
    `now` and waits from `sleep`. With `echo_cancel` set, a `VoiceBargeIn` while the reply plays
    cuts it and opens the owner's utterance from the voice's onset.
    """

    def __init__(
        self,
        config: TurnsConfig,
        audio_config: AudioConfig,
        heartbeat_config: HeartbeatConfig,
        bus: EventBus,
        speech_in: SpeechInputPort | None,
        speech_out: SpeechOutputPort,
        typed: TypedMode,
        runs: SpeakerRuns,
        faces: FaceSourcePort | None,
        responder: ResponderPort,
        thoughts: ThoughtPort,
        riders: Riders,
        turns: TurnLog,
        pauses: PauseLog,
        proposals: ProposalStore,
        clock: ConversationClock,
        quiet_hours: Callable[[float], bool],
        gate: NameGate,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        cut_in: bool = False,
        off_record: Callable[[], bool] = lambda: False,
        presented: Callable[[str, str, float], None] = lambda question_id, turn_id, ts: None,
        unpresented: Callable[[str], None] = lambda question_id: None,
        ended: Callable[[str], bool] = lambda question_id: False,
        muted: Callable[[], bool] = lambda: False,
        transcription: Transcription | None = None,
    ):
        self._tick_s = config.tick_ms / 1000
        self._start_silence_s = config.start_silence_s
        self._transcript_lead_s = config.transcript_lead_s
        self._gate = gate
        self._muted = muted
        self._held = QueuedSpeech()
        self._bus = bus
        self._audio = audio_config
        self._speech_in = speech_in
        self._speech_out = speech_out
        self._speaking_stop_ts: float | None = None
        self._guard = BackchannelGuard(config)
        self._runs = runs
        self._now = now
        self._sleep = sleep
        self._cut_in = cut_in
        self._responder = responder
        self._thoughts = thoughts
        self._riders = riders
        self._riding: dict[str, Thought] = {}
        self._current: tuple[Injection, SpeechProposal | None] | None = None
        self._seconds: list[str] = []
        self._delivered: dict[str, Thought] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._lock = asyncio.Lock()
        channel: Literal["voice", "text"] = "text" if speech_in is None else "voice"
        self._duplex = HalfDuplex(audio_config, speech_in, speech_out)
        self._sounded = False
        self._owed: Injection | None = None
        self._machine = TurnStateMachine(bus, now(), self._speaking)
        self._runner = ReplyRunner(self._machine, speech_out, responder, now)
        self._recorder = TurnRecorder(turns, bus, clock, channel, now, off_record=off_record)
        self._pause = PauseRecorder(pauses, clock)
        self._replies = CommitSequence(
            self._machine,
            self._runner,
            self._recorder,
            self._pause,
            speech_in,
            runs,
            speech_out,
            typed,
            responder,
            self._resolve,
            self._held,
            now,
            sleep,
        )
        self._utterance = UtteranceTracker(
            config,
            self._machine,
            self._pause,
            self._replies,
            responder,
            runs,
            speech_in,
            task_started=lambda: self._note("task_started", "Acted on your words at the pause"),
            bus=bus,
            now=now,
            transcription=transcription,
        )
        self._interruption = Interruption(
            self._machine, self._pause, self._utterance, self._runner, speech_out.audio_started
        )
        self._deferred = QueuedSpeech()
        self._queue = ProposalQueue(
            heartbeat_config,
            bus,
            proposals,
            self._machine,
            faces,
            quiet_hours,
            riders,
            ended=ended,
            now=now,
        )
        self._interjection = Interjection(
            self._runner,
            self._recorder,
            self._queue,
            speech_out,
            typed,
            responder,
            self._resolve,
            now,
            sleep,
            presented=presented,
            unpresented=unpresented,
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
            WorkerEvent,
            WorkerNotice,
            SessionFinished,
            SessionBridgeFault,
            ThoughtPassed,
            PresenceRollup,
        )
        ticker = None
        try:
            await opened.wait()
            await self._queue.load(self._now() - 7 * 86_400)
            ticker = asyncio.create_task(self._tick_loop())
            async for event in subscription:
                async with self._lock:
                    await self._handle(event, self._now())
        finally:
            if ticker is not None:
                ticker.cancel()
            subscription.close()

    async def barge_in(self, source: Literal["key", "voice"]):
        """Stops the speech in progress; does nothing outside the speaking states."""
        async with self._lock:
            if source == "key":
                await self._stop(self._now())
            else:
                await self._barge_in(source, self._now())

    async def flush_transcribed(self):
        """Pastes the open utterance's unsent words as transcription ends, then drops it."""
        async with self._lock:
            await self._utterance.flush_transcribed()
        await self.drop_utterance()

    async def drop_utterance(self):
        """Drops the user's utterance and returns to `idle`; does nothing in the other states.

        The utterance's words stay uncommitted and its open pause goes unrecorded.
        """
        async with self._lock:
            state = self._machine.state
            if state != "user_speaking" and state not in PAUSED:
                return
            logger.info("Utterance dropped in {}", state)
            self._utterance.drop()
            self._speech_in.abandon()
            self._guard.clear()
            self._machine.enter("idle", self._now())

    async def propose_speech(self, proposal: SpeechProposal) -> ProposalOutcome:
        """Evaluates `proposal` through the gate, stores it and returns the outcome.

        An accepted proposal starts speaking at once; a deferred one waits for a later idle tick.
        """
        async with self._lock:
            return await self._propose(proposal, self._now())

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
            case WorkerEvent(
                status="done" | "waiting" | "failed", started_by="quick", quiet=False
            ):
                if event.deliver == "on_ask" or event.by_owner or (
                    event.status in ("done", "waiting") and not event.speech
                ):
                    return
                await self._propose(self._queue.from_worker(event, now), now)
            case WorkerNotice(kind="question", by_owner=False):
                await self._propose(self._queue.from_question(event, now), now)
            case SessionFinished():
                await self._propose(self._queue.from_session(event, now), now)
            case SessionBridgeFault():
                await self._propose(self._queue.from_bridge_fault(event, now), now)
            case ThoughtPassed(thought=Thought(level="second") as thought):
                self._seconds.append(thought.thought_id)
                await self._route_seconds(now)
            case PresenceRollup():
                self._recorder.rollup = event

    def _speaking(self):
        """Clears the owed retelling when a speaking state begins."""
        self._owed = None

    def _sounding(self) -> bool:
        """Returns whether the running interjection has played its first audio."""
        self._sounded = self._sounded or self._speech_out.audio_started()
        return self._sounded

    async def _on_speech_started(self, onset_ts: float, now: float):
        self._speaking_stop_ts = None
        if await self._interruption.resume(onset_ts, now):
            self._guard.clear()
            return
        if self._machine.state == "interjecting" and not self._sounding():
            await self._hold_interjection(onset_ts, now)
            return
        speaking = self._machine.state in SPEAKING
        if self._guard.pending or (speaking and not self._speech_out.is_playing()):
            if not self._guard.pending:
                self._gate.reset()
            self._guard.started(onset_ts)
        elif not speaking:
            await self._utterance.speech_started(onset_ts, now)

    def _on_speech_stopped(self, offset_ts: float):
        if self._machine.state in SPEAKING:
            self._speaking_stop_ts = offset_ts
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
            logger.info("Wordless sound in {} left the turn with Jarvis", self._machine.state)
            self._speech_in.abandon()
            return
        await self._take_turn(onset_ts, offset_ts, now)

    async def _hold_speech(self):
        """Flushes the speech heard during the reply and holds it with its speaker runs."""
        final = await self._speech_in.flush()
        if not final.text.strip():
            return
        count = len(final.text.split())
        logger.info("Held {} words heard in {}", count, self._machine.state)
        self._held.hold_voice(final, self._runs.heard(final))
        self._note("held_speech", f"Held {count} words for after the reply")

    async def _hold_interjection(self, onset_ts: float, now: float):
        """Holds the interjection the owner spoke over before its first audio."""
        current, self._current = self._current, None
        await self._runner.cut()
        logger.info("Interjection held: the owner started speaking")
        if current is not None:
            injection, proposal = current
            if self._responder.streamed(injection):
                self._owed = self._responder.held(injection.source_ref, injection.kind)
            elif proposal is not None:
                self._queue.hold_back(proposal)
            label = injection.kind.replace("_", " ")
            self._note("held_item", f"Held: {label} waits for a quiet moment")
        self._utterance.begin(onset_ts)
        self._machine.enter("user_speaking", now)

    async def _barge_in(
        self, source: Literal["key", "voice"], now: float, onset_ts: float | None = None
    ):
        if self._machine.state in SPEAKING:
            self._note("cut", f"Reply cut by {'the key' if source == 'key' else 'your voice'}")
        await self._interruption.barge_in(source, now, onset_ts)

    async def _take_turn(self, onset_ts: float, offset_ts: float | None, now: float):
        if self._machine.state in SPEAKING:
            await self._barge_in("voice", now, onset_ts)
        else:
            await self._utterance.speech_started(onset_ts, now)
        if offset_ts is not None:
            self._stopped(offset_ts)

    async def _on_partial(self, event: PartialTranscript, now: float):
        if self._guard.pending:
            self._guard.hear(event.text)
            hit = self._gate.match_new(event.tokens)
            if hit is not None and self._machine.state in SPEAKING:
                logger.info("Addressed by name in {}", self._machine.state)
                offset_ts = self._guard.offset_ts
                self._guard.clear()
                await self._take_turn(hit.sentence_start_ts, offset_ts, now)
            elif (
                self._machine.state in SPEAKING
                and not self._speech_out.is_playing()
                and event.text.strip()
            ):
                logger.info("Words heard in {} with nothing playing", self._machine.state)
                onset_ts, offset_ts = self._guard.onset_ts, self._guard.offset_ts
                self._guard.clear()
                await self._take_turn(onset_ts, offset_ts, now)
        state = self._machine.state
        if state in SPEAKING:
            return
        if state == "idle":
            return
        self._utterance.heard(event)

    async def _tick_loop(self):
        while True:
            await self._sleep(self._tick_s)
            async with self._lock:
                await self._tick(self._now())

    async def _tick(self, now: float):
        state = self._machine.state
        if self._deferred.pending and state != "user_speaking" and state not in PAUSED:
            self._held.put_back(self._deferred.take())
        await self._pause.watch(now, self._speech_out.audio_started())
        if state == "interjecting":
            self._sounding()
        await self._settle_guard(now)
        self._duplex.update(now)
        self._queue.expire(now)
        await self._utterance.open_pause(now)
        if self._machine.state in PAUSED:
            await self._utterance.advance(now)
        await self._route_seconds(now)
        if self._machine.state != "idle":
            return
        if self._held.pending:
            if self._muted():
                self._spawn(self._replies.write_held(now))
                return
            self._machine.enter("answer_speaking", now)
            self._runner.start(self._replies.queued(now))
            return
        if self._owed is not None:
            owed, self._owed = self._owed, None
            self._retell(owed, now)
            return
        accepted = self._queue.retry(now)
        if accepted is not None:
            self._interject(accepted, now)

    async def _stop(self, now: float):
        """Stops the reply by key and writes the held speech with no reply.

        System 1's generation is interrupted in every state; a paused utterance is dropped.
        """
        if self._machine.state in PAUSED:
            logger.info("Key stop in {}: the utterance is dropped", self._machine.state)
            self._utterance.drop()
            self._speech_in.abandon()
            self._guard.clear()
            self._machine.enter("idle", now)
            await self._responder.interrupt()
            return
        if self._machine.state in SPEAKING:
            await self._barge_in("key", now)
        else:
            await self._responder.interrupt()
        if self._held.pending:
            self._spawn(self._replies.write_held(now))

    async def _submit_text(self, text: str, now: float):
        if self._machine.state in PAUSED:
            logger.info("Typed line waits for the spoken turn in {}", self._machine.state)
            self._deferred.hold_text(text)
            return
        if self._machine.state in SPEAKING:
            if not self._gate.addresses(text):
                logger.info("Held a typed line in {}", self._machine.state)
                self._held.hold_text(text)
                return
            await self._barge_in("key", now)
        self._machine.enter("answer_speaking", now)
        self._runner.start(self._replies.text(text, now))

    async def _propose(self, proposal: SpeechProposal, now: float) -> ProposalOutcome:
        outcome = await self._queue.propose(proposal, now)
        if outcome == "accepted":
            self._interject(proposal, now)
        return outcome

    def _retell(self, injection: Injection, now: float):
        """Raises again an item whose reply stayed unheard, with the catch-up line alone."""
        self._current = (injection, None)
        self._sounded = False
        self._machine.enter("interjecting", now)
        self._runner.start(self._interjection.retell(injection, now))

    def _interject(self, proposal: SpeechProposal, now: float):
        self._current = (proposal.injection, proposal)
        self._sounded = False
        self._machine.enter("interjecting", now)
        task = self._runner.start(self._interjection.deliver(proposal, now))
        task.add_done_callback(lambda _: self._interjection.closed(proposal))

    async def _route_seconds(self, now: float):
        state = self._machine.state
        cutting = self._cut_in and self._runner.speaking()
        live = self._runner.streaming or self._responder.generating or cutting
        if state == "user_speaking" or state in PAUSED or not live:
            self._ride_seconds()
            return
        for thought_id in list(self._seconds):
            if self._riders.taken(thought_id):
                continue
            if not cutting and not self._responder.generating:
                continue
            self._seconds.remove(thought_id)
            thought = self._riding.pop(thought_id, None)
            if thought is not None:
                self._riders.withdraw(thought_id)
            else:
                thought = self._thoughts.take_second(thought_id)
            if thought is None:
                continue
            self._delivered[thought_id] = thought
            if cutting:
                self._spawn(self._cut_into(thought))
            else:
                self._steer(thought)

    def _spawn(self, coroutine: Coroutine[Any, Any, None]):
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _steer(self, thought: Thought):
        self._spawn(self._steer_thought(thought))

    async def _steer_thought(self, thought: Thought):
        try:
            steered = await self._runner.steer(self._injection(thought))
        except Exception:
            logger.exception("Thought {} failed to steer", thought.thought_id)
            return
        if not steered:
            self._resolve(thought.thought_id, None, None)

    async def _cut_into(self, thought: Thought):
        """Delivers `thought` with a cut of the playing speech at the next word.

        While System 1 generates, the steer carries the cut's point and the reply stops its
        own speech at that word. Between replies the speech stops at the word and the
        interjection carries where it stopped.
        """
        try:
            word = self._runner.word_cut()
            point = word.point()
            if self._responder.generating:
                injection = self._injection(thought, point or (None, ""))
                if await self._runner.steer(injection, word):
                    return
            cut = await self._runner.cut_at_word(word)
            if cut is not None:
                self._responder.heard_last(cut.spoken_prefix)
            heard = (cut.clause_text, cut.heard_words) if cut is not None else None
            await self._interject_thought(
                thought, self._now(), self._injection(thought, heard)
            )
        except Exception:
            logger.exception("Thought {} failed to cut in", thought.thought_id)
            self._resolve(thought.thought_id, None, None)

    async def _interject_thought(
        self, thought: Thought, now: float, injection: Injection | None = None
    ):
        injection = injection or self._injection(thought)
        self._current = (injection, None)
        self._sounded = False
        self._machine.enter("interjecting", now)
        self._runner.start(self._interjection.repair(thought.thought_id, injection, now))

    def _ride_seconds(self):
        """Offers each waiting second thought to ride with the owner's next query."""
        for thought_id in self._seconds:
            if thought_id in self._riding:
                continue
            thought = self._thoughts.take_second(thought_id)
            if thought is None:
                continue
            self._riding[thought_id] = thought
            self._riders.offer(
                Rider(key=thought_id, injection=self._injection(thought)),
                lambda thought_id=thought_id: self._rode(thought_id),
                lambda: None,
            )

    def _rode(self, thought_id: str):
        """Resolves the second thought `thought_id`, carried by the owner's query, as absorbed."""
        self._riding.pop(thought_id, None)
        if thought_id in self._seconds:
            self._seconds.remove(thought_id)
        logger.info("Thought {} rode with the turn", thought_id)
        self._bus.publish(
            ThoughtResolved(ts=self._now(), thought_id=thought_id, fate="absorbed", turn_id=None)
        )

    def _note(self, kind: QueueNoteKind, text: str):
        self._bus.publish(QueueNoted(ts=self._now(), kind=kind, text=text))

    def _injection(self, thought: Thought, cut: tuple[str | None, str] | None = None) -> Injection:
        lines = [SignalRenderer().render([second_thought(thought)])]
        if cut is not None:
            lines.append(SignalRenderer().render([speech_cut(*cut)]))
        return Injection(kind="second_thought", lines=lines, source_ref=thought.thought_id)

    def _resolve(self, thought_id: str, fate: ThoughtFate | None, turn_id: str | None):
        thought = self._delivered.pop(thought_id, None)
        if thought is None:
            return
        if fate is None:
            logger.info("Thought {} returns to the queue", thought_id)
            self._thoughts.put_back([thought])
            return
        logger.info("Thought {} {}", thought_id, fate)
        self._bus.publish(
            ThoughtResolved(ts=self._now(), thought_id=thought_id, fate=fate, turn_id=turn_id)
        )
