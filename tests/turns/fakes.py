import asyncio
import heapq
import itertools
from collections.abc import AsyncIterator, Awaitable

import numpy as np

from jarvis.contracts import (
    AnswerUnit,
    Event,
    Expression,
    FaceFrame,
    FinalTranscript,
    Gaze,
    Heard,
    HeardRun,
    HumanState,
    Injection,
    Lane,
    PauseRecord,
    Person,
    PlaybackCut,
    ProposalResolved,
    SpeakerLabel,
    SpeechProposal,
    SpokenClause,
    SpokenResult,
    Thought,
    Token,
    TurnRecord,
    Word,
)
from jarvis.turns.riders import Riders

WORD_S = 0.1


class PlainMatcher:
    """`LexiconMatcher` that leaves the words as they are."""

    def correct_words(self, words: list[Word]) -> tuple[str, list]:
        """Returns the words joined as they came, with no corrections."""
        return " ".join(word.text for word in words), []


class FakePeople:
    """People whose labels and roster are set by the test; `introduce` and `forget` record.

    `correct_speaker` answers from the roster's names.
    """

    def __init__(self, roster: list[Person] | None = None):
        self.roster = roster or []
        self.by_utterance: dict[str, list[SpeakerLabel]] = {}
        self.introduced: list[tuple[str, str | None]] = []
        self.forgotten: list[str] = []
        self.voices_forgotten: list[str] = []

    async def introduce(self, name: str, label: str | None = None) -> Person:
        """Records the call and returns the named person."""
        self.introduced.append((name, label))
        return Person(
            person_id="PN-1", name=name, guest_number=1, created_ts=0.0, last_spoken_ts=None
        )

    async def forget_person(self, name: str) -> bool:
        """Records the call and returns whether `name` is in the roster."""
        self.forgotten.append(name)
        return any(person.name == name for person in self.roster)

    async def forget_voice(self, name: str) -> bool:
        """Records the call and returns whether `name` is in the roster."""
        self.voices_forgotten.append(name)
        return any(person.name == name for person in self.roster)

    async def correct_speaker(self, said_by: str | None, turns: list[TurnRecord]) -> int | None:
        """Returns 1 when `said_by` is absent or in the roster, else None."""
        if said_by is None:
            return 1
        return 1 if any(person.name == said_by for person in self.roster) else None

    async def settled(self, utterance_id: str) -> None:
        """Returns at once; the labels are set by the test."""

    def labels(self, utterance_id: str) -> list[SpeakerLabel]:
        """Returns the labels set for `utterance_id`."""
        return list(self.by_utterance.get(utterance_id, []))


def heard(text: str, display: str = "Alex", person_id: str | None = "owner") -> Heard:
    """Returns `text` as one run of `display`."""
    return Heard(
        runs=[
            HeardRun(
                person_id=person_id,
                display=display,
                band="known",
                text=text,
                start_ts=0.0,
                end_ts=0.0,
            )
        ]
    )


def spoken(heard: Heard) -> str:
    """Returns the words of every run of `heard`."""
    return " ".join(run.text for run in heard.runs)


def label(
    display: str, start_ts: float, end_ts: float, person_id: str | None = "owner", band="known"
) -> SpeakerLabel:
    """Returns the label of a segment of `display` from `start_ts` to `end_ts`."""
    return SpeakerLabel(
        segment_id=f"SG-{start_ts}",
        start_ts=start_ts,
        end_ts=end_ts,
        person_id=person_id,
        display=display,
        band=band,
        score=0.8,
    )


async def settle():
    """Lets every ready task and thread hop run."""
    for _ in range(30):
        await asyncio.sleep(0)
    await asyncio.sleep(0.001)
    for _ in range(30):
        await asyncio.sleep(0)


async def drain(limit: int = 200) -> None:
    """Yields to the loop until no callback is ready, at most `limit` times.

    A thread hop then runs once while the loop's default executor holds queued or running work.
    """
    loop = asyncio.get_running_loop()
    for _ in range(limit):
        await asyncio.sleep(0)
        if not getattr(loop, "_ready", True):
            break
    executor = getattr(loop, "_default_executor", None)
    if executor is not None and (
        executor._work_queue.qsize() or executor._idle_semaphore._value < len(executor._threads)
    ):
        await settle()


async def first(*awaitables: Awaitable[object]):
    """Waits for the first of `awaitables` and cancels the rest."""
    tasks = [asyncio.ensure_future(a) for a in awaitables]
    _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for task in pending:
        task.cancel()


class VirtualClock:
    """Wall time that moves only through `advance`, waking sleepers in deadline order."""

    def __init__(self, start: float = 1_000_000.0):
        self.t = start
        self._sleepers: list[tuple[float, int, asyncio.Future[None]]] = []
        self._order = itertools.count()

    def now(self) -> float:
        """Returns the virtual time."""
        return self.t

    async def sleep(self, seconds: float):
        """Waits until the virtual time has moved `seconds` ahead."""
        future = asyncio.get_running_loop().create_future()
        heapq.heappush(self._sleepers, (self.t + seconds, next(self._order), future))
        await future

    async def advance(self, seconds: float):
        """Moves the virtual time ahead by `seconds`, letting each woken sleeper run.

        Thread hops run at the start and at the end; between sleepers the ready queue drains.
        """
        end = self.t + seconds
        await settle()
        while self._sleepers and self._sleepers[0][0] <= end:
            deadline, _, future = heapq.heappop(self._sleepers)
            self.t = max(self.t, deadline)
            if not future.done():
                future.set_result(None)
            await drain()
        self.t = end
        await settle()


class RecordingBus:
    """Event bus that keeps every published event in `events`."""

    def __init__(self):
        self.events: list[Event] = []

    def publish(self, event: Event):
        """Records `event`."""
        self.events.append(event)

    def of[E](self, kind: type[E]) -> list[E]:
        """Returns the published events of `kind`."""
        return [e for e in self.events if isinstance(e, kind)]


class FakeSpeechInput:
    """Speech input whose `transcript()` and `flush()` return `final`.

    Records mute, barge-in, echo, the transcripts read, the utterances closed and the abandons.
    """

    def __init__(self):
        self.muted: list[bool] = []
        self.echo_listening: list[bool] = []
        self.final: FinalTranscript | None = None
        self.flushes = 0
        self.transcripts = 0
        self.closed: list[FinalTranscript] = []
        self.abandons = 0

    def set_muted(self, muted: bool):
        """Records the call."""
        self.muted.append(muted)

    def set_echo_listening(self, active: bool):
        """Records the call."""
        self.echo_listening.append(active)

    def recent_audio(self, seconds: float) -> np.ndarray:
        """Returns `seconds` of silence."""
        return np.zeros(int(seconds * 16_000), np.float32)

    async def transcript(self) -> FinalTranscript:
        """Returns `final`."""
        self.transcripts += 1
        return self.final

    def close(self, final: FinalTranscript):
        """Records the transcript the utterance closed on."""
        self.closed.append(final)

    async def flush(self) -> FinalTranscript:
        """Returns `final`."""
        self.flushes += 1
        return self.final

    def abandon(self):
        """Counts the call."""
        self.abandons += 1


class FakeSpeechOutput:
    """Speech output that plays each utterance for `WORD_S` virtual seconds per word.

    The first clause sounds `lead_s` after it arrives. `stop()` cuts the latest playing utterance
    at half its words.
    """

    def __init__(self, clock: VirtualClock):
        self._clock = clock
        self._stop = asyncio.Event()
        self._playing: dict[str, str] = {}
        self._texts: dict[str, list[str]] = {}
        self._sounded: set[str] = set()
        self._cuts: dict[str, PlaybackCut] = {}
        self.progress: list[tuple[str, float] | None] = []
        self._progress: tuple[str, float] | None = None
        self.said: list[tuple[Lane, str]] = []
        self.stops = 0
        self.gap = False
        self.lead_s = 0.0

    async def say(
        self, clauses: AsyncIterator[SpokenClause], utterance_id: str
    ) -> SpokenResult:
        """Plays each clause as it arrives, recording it by lane."""
        stop = self._stop
        texts = self._texts[utterance_id] = []
        first_audio: list[float] = []

        async def play():
            async for clause in clauses:
                text = clause.text.strip()
                if stop.is_set() or not text:
                    continue
                self.said.append((clause.lane, text))
                texts.append(text)
                if not first_audio:
                    if self.lead_s:
                        await first(self._clock.sleep(self.lead_s), stop.wait())
                        if stop.is_set():
                            return
                    first_audio.append(self._clock.now())
                    self._sounded.add(utterance_id)
                self._playing[utterance_id] = text
                await first(self._clock.sleep(WORD_S * len(text.split())), stop.wait())
                if not stop.is_set():
                    del self._playing[utterance_id]

        await first(play(), stop.wait())
        cut = self._cuts.pop(utterance_id, None) if stop.is_set() else None
        del self._texts[utterance_id]
        self._sounded.discard(utterance_id)
        if stop.is_set():
            return self._result(
                utterance_id,
                cut.spoken_prefix if cut else " ".join(texts),
                first_audio[0] if first_audio else None,
                True,
                cut,
            )
        return self._result(
            utterance_id, " ".join(texts), first_audio[0] if first_audio else None, False
        )

    async def play_clip(self, name: str, utterance_id: str) -> SpokenResult:
        """Returns the clip name as spoken."""
        return self._result(utterance_id, name, self._clock.now(), False)

    def stop(self) -> PlaybackCut | None:
        """Stops every utterance and cuts the latest playing clause at half its words."""
        self.stops += 1
        self._stop.set()
        self._stop = asyncio.Event()
        if not self._playing:
            return None
        utterance_id, text = list(self._playing.items())[-1]
        texts = self._texts.get(utterance_id, [text])
        words = text.split()
        cut = PlaybackCut(
            utterance_id=utterance_id,
            clause_index=len(texts) - 1,
            clause_text=text,
            fraction_played=0.5,
            spoken_prefix=" ".join([*texts[:-1], *words[: len(words) // 2]]),
        )
        self._cuts[utterance_id] = cut
        return cut

    def is_playing(self) -> bool:
        """Returns whether samples play; `gap` holds the silence between two clauses."""
        return bool(self._playing) and not self.gap

    def speaking(self) -> bool:
        """Returns whether an utterance is open."""
        return bool(self._texts)

    def audio_started(self) -> bool:
        """Returns whether an open utterance has played its first clause."""
        return bool(self._sounded)

    def current_clause_text(self) -> str | None:
        """Returns the latest playing utterance."""
        return list(self._playing.values())[-1] if self._playing else None

    def current_clause_progress(self) -> tuple[str, float] | None:
        """Pops the next recorded progress, repeating the last one once the list runs out."""
        if self.progress:
            self._progress = self.progress.pop(0)
        return self._progress

    def _result(
        self,
        utterance_id: str,
        text: str,
        first_audio_ts: float | None,
        stopped: bool,
        cut: PlaybackCut | None = None,
    ) -> SpokenResult:
        return SpokenResult(
            utterance_id=utterance_id,
            text_spoken=text,
            first_audio_ts=first_audio_ts,
            finished_ts=self._clock.now(),
            was_stopped=stopped,
            cut=cut,
        )


class FakeFaceSource:
    """Face source with two frames 100 ms apart ending now, looking at `gaze`."""

    def __init__(self, clock: VirtualClock, gaze: Gaze | None):
        self._clock = clock
        self.gaze = gaze
        self.state: HumanState | None = None

    def window(self, ms: int) -> list[FaceFrame]:
        """Returns the frames, or none when `gaze` is None."""
        if self.gaze is None:
            return []
        now = self._clock.now()
        return [frame(now - 0.1, self.gaze), frame(now, self.gaze)]

    def latest_state(self) -> HumanState | None:
        """Returns `state`."""
        return self.state


class EchoVoice:
    """Voice that speaks each answer unit as its own text and tags it `understatement`."""

    def __init__(self):
        self.last_humour_types: list[str] = []

    async def speak(self, units: AsyncIterator[AnswerUnit]) -> AsyncIterator[SpokenClause]:
        """Yields one clause per answer unit."""
        self.last_humour_types = []
        async for unit in units:
            self.last_humour_types.append("understatement")
            yield SpokenClause(text=unit.text, lane="answer")


class FakeVoice(EchoVoice):
    """Voice that speaks each answer unit as `worded`."""

    def __init__(self, worded: str):
        super().__init__()
        self.worded = worded

    async def speak(self, units: AsyncIterator[AnswerUnit]) -> AsyncIterator[SpokenClause]:
        """Yields `worded` once per answer unit."""
        self.last_humour_types = []
        async for _ in units:
            self.last_humour_types.append("understatement")
            yield SpokenClause(text=self.worded, lane="answer")


class FakeReply:
    """A listening reply: `ready` and the `outcome` it names, and whether speech waits."""

    def __init__(self):
        self.ready = asyncio.Event()
        self.outcome: str | None = None
        self.speech_waiting = False

    def mark_ready(self, outcome: str):
        """Sets `ready` with `outcome`; a reply of `words` has speech waiting."""
        self.outcome = outcome
        self.speech_waiting = outcome == "words"
        self.ready.set()


class FakeResponder:
    """Responder that streams `reply` after `delay_s` virtual seconds.

    `interrupt` ends the stream; `more` units follow `reply`. With `wait_for_steer`, the stream
    holds after them until `steer` is called and then yields each of `steered`. Each started
    piece is ready at once with `start_outcome`, or waits for the test when it is None.
    `listen` records each piece and its `on_act`; `yield_floor` counts.
    """

    def __init__(self, clock: VirtualClock, reply: str):
        self._clock = clock
        self.reply = reply
        self.delay_s = 0.0
        self.calls: list[TurnRecord] = []
        self.speech_ends: list[float | None] = []
        self.anticipated: list[Heard] = []
        self.anticipated_audio: list[float] = []
        self.on_acts: list = []
        self.yields = 0
        self.played: list[str] = []
        self.started: list[FakeReply] = []
        self.start_outcome: str | None = "words"
        self.error: Exception | None = None
        self.injected: list[Injection] = []
        self.conversations: list[str] = []
        self.heard_texts: list[str] = []
        self.heard_last_texts: list[str] = []
        self.steered_with: list[Injection] = []
        self.steer_gate: asyncio.Event | None = None
        self.inject_reply = reply
        self.more: list[str] = []
        self.wait_for_steer = False
        self.steered: list[str] = []
        self.interrupts = 0
        self.generating = False
        self.last_injected_ids = ["M-1"]
        self.voice = EchoVoice()
        self._interrupted = asyncio.Event()
        self._steer = asyncio.Event()
        self.riders: Riders | None = None
        self.rode: list[list[str]] = []
        self.held_replies: list[tuple[str, str]] = []

    def listen(self, heard: Heard, utterance_id: str, audio_end_ts: float, on_act):
        """Records the piece and the audio it covers, and returns the future of the started reply.

        With `riders` set, the reply takes the waiting riders, records their lines in `rode`
        and absorbs them, as a query that reached the session.
        """
        self.anticipated.append(heard)
        self.anticipated_audio.append(audio_end_ts)
        self.on_acts.append(on_act)
        if self.riders is not None:
            taken = self.riders.take()
            self.rode.append([line for rider in taken for line in rider.injection.lines])
            self.riders.absorbed(taken)
        reply = FakeReply()
        if self.start_outcome is not None:
            reply.mark_ready(self.start_outcome)
        self.started.append(reply)
        future: asyncio.Future[FakeReply] = asyncio.get_running_loop().create_future()
        future.set_result(reply)
        return future

    async def yield_floor(self, played: str = ""):
        """Counts the call and records the words that played."""
        self.yields += 1
        self.played.append(played)

    def connection_line(self) -> str:
        """Returns the connection-trouble line."""
        return "The connection dropped."

    async def mind(
        self, turn: TurnRecord, speech_end_ts: float | None = None
    ) -> AsyncIterator[AnswerUnit]:
        """Records the call and streams `reply` as one answer unit, then the steered answer."""
        self.calls.append(turn)
        self.speech_ends.append(speech_end_ts)
        async for unit in self._stream(self.reply):
            yield unit

    async def inject(
        self, injection: Injection, conversation_id: str
    ) -> AsyncIterator[AnswerUnit]:
        """Records the injection and its conversation, and streams `inject_reply`."""
        self.injected.append(injection)
        self.conversations.append(conversation_id)
        async for unit in self._stream(self.inject_reply):
            yield unit

    def heard(self, text: str):
        """Records the words the room heard of a cut query."""
        self.heard_texts.append(text)

    def streamed(self, injection: Injection) -> bool:
        """Returns whether `inject` received `injection`."""
        return any(sent is injection for sent in self.injected)

    def held(self, source_ref: str, kind: str) -> Injection:
        """Records the injection whose reply stayed unheard and returns its catch-up injection."""
        self.held_replies.append((source_ref, kind))
        return Injection(
            kind=kind, lines=[f"[Context]: the reply to {source_ref} stayed unheard"],
            source_ref=source_ref,
        )

    def heard_last(self, text: str):
        """Records the words that played of the latest finished query."""
        self.heard_last_texts.append(text)

    async def steer(self, injection: Injection) -> bool:
        """Records the injection and lets the held stream go on with the steered answer.

        A `steer_gate` holds the call open until the test sets it.
        """
        self.steered_with.append(injection)
        if self.steer_gate is not None:
            await self.steer_gate.wait()
        self._steer.set()
        return True

    async def interrupt(self, played: str | None = None):
        """Ends the running stream."""
        self.interrupts += 1
        if played is not None:
            self.played.append(played)
        self._interrupted.set()

    async def _stream(self, reply: str) -> AsyncIterator[AnswerUnit]:
        interrupted = self._interrupted = asyncio.Event()
        self._steer = asyncio.Event()
        self.generating = True
        try:
            if self.delay_s:
                await first(self._clock.sleep(self.delay_s), interrupted.wait())
            if not interrupted.is_set() and reply:
                yield AnswerUnit(text=reply)
                for text in self.more:
                    yield AnswerUnit(text=text)
            if self.wait_for_steer and not interrupted.is_set():
                await first(self._steer.wait(), interrupted.wait())
                for text in self.steered:
                    if not interrupted.is_set():
                        yield AnswerUnit(text=text)
            if self.error is not None:
                raise self.error
        finally:
            self.generating = False


class FakeThoughts:
    """Thought port over the thoughts a test queues."""

    def __init__(self):
        self.queued: dict[str, Thought] = {}

    def take(self, conversation_id: str) -> list[Thought]:
        """Returns and removes every queued thought."""
        taken = list(self.queued.values())
        self.queued.clear()
        return taken

    def put_back(self, thoughts: list[Thought]):
        """Returns `thoughts` to the front of the queue, oldest first."""
        returned = {thought.thought_id: thought for thought in thoughts}
        self.queued = returned | self.queued

    def take_second(self, thought_id: str) -> Thought | None:
        """Returns and removes the queued thought `thought_id`."""
        return self.queued.pop(thought_id, None)


class FakeTurnLog:
    """In-memory turn log."""

    def __init__(self):
        self.records: list[TurnRecord] = []

    async def append(self, record: TurnRecord):
        """Stores `record`."""
        self.records.append(record)

    async def get(self, turn_id: str) -> TurnRecord | None:
        """Returns turn `turn_id`, or None."""
        return next((r for r in self.records if r.turn_id == turn_id), None)

    async def conversation(self, conversation_id: str) -> list[TurnRecord]:
        """Returns the turns of one conversation."""
        return [r for r in self.records if r.conversation_id == conversation_id]

    async def since(self, ts: float) -> list[TurnRecord]:
        """Returns the user voice turns that start after `ts`."""
        return [
            r
            for r in self.records
            if r.t_start > ts and r.speaker == "user" and r.channel == "voice"
        ]


class FakePauseLog:
    """In-memory pause log."""

    def __init__(self, records: list[PauseRecord] | None = None):
        self.records: list[PauseRecord] = records or []

    async def append(self, record: PauseRecord):
        """Stores `record`."""
        self.records.append(record)

    async def all(self, mode: str | None = None) -> list[PauseRecord]:
        """Returns every record."""
        return self.records


class FakeProposalStore:
    """In-memory proposal store."""

    def __init__(self):
        self.records: list[tuple[SpeechProposal, str]] = []

    async def record(self, proposal: SpeechProposal, outcome: str):
        """Stores the proposal and its outcome."""
        self.records.append((proposal, outcome))

    async def resolve(self, event: ProposalResolved):
        """Does nothing."""


class FakeConversationStore:
    """In-memory conversation store."""

    def __init__(self):
        self.opened: list[tuple[str, float]] = []
        self.closed: list[tuple[str, float, int]] = []

    async def open(self, conversation_id: str, started_ts: float):
        """Records the opening."""
        self.opened.append((conversation_id, started_ts))

    async def close(self, conversation_id: str, ended_ts: float, n_turns: int):
        """Records the closing."""
        self.closed.append((conversation_id, ended_ts, n_turns))


def frame(ts: float, gaze: Gaze | None, jaw: float = 0.3, brow: float = 0.2) -> FaceFrame:
    return FaceFrame(
        ts=ts,
        face_present=gaze is not None,
        gaze=gaze,
        gaze_conf=0.9,
        head_yaw_deg=0.0,
        head_pitch_deg=0.0,
        jaw_open=jaw,
        brow_lowerer=brow,
        eyes_closed=0.0,
        lip_corner_pull=0.0,
        upper_lip_raiser=0.0,
        mouth_funnel_or_pucker=0.0,
    )


def human(present: bool = True, activity: str = "sitting") -> HumanState:
    return HumanState(
        ts=0.0,
        present=present,
        n_people=int(present),
        identity=None,
        identity_conf=0.0,
        attention="screen" if present else None,
        head_yaw_deg=None,
        head_pitch_deg=None,
        expression=Expression(top_label=None, valence=None, arousal=None, conf=0.0),
        activity=activity,
        activity_conf=0.9,
        description="Alex is at the desk.",
        description_source="template",
        description_age_s=0.0,
    )


def proposal(source: str, priority: int, now: float, ref: str = "K-1") -> SpeechProposal:
    return SpeechProposal(
        proposal_id=f"Q-{ref}",
        source=source,
        source_ref=ref,
        priority=priority,
        injection=Injection(
            kind="heartbeat" if source == "heartbeat" else "task",
            lines=["[Context]: Mention the new page." if source == "heartbeat" else "[Task]: Done"],
            source_ref=ref,
        ),
        evidence_ids=[],
        created_ts=now,
        expires_ts=now + 600,
    )


def thought(thought_id: str = "R-1", text: str = "The paper is from 2019.") -> Thought:
    return Thought(
        thought_id=thought_id,
        conversation_id="C-1",
        level="second",
        text=text,
        grounds="the wiki page",
        as_of_turn_id="T-1",
        fate="queued",
        created_ts=0.0,
    )


def turn(conversation_id: str, text: str = "hello") -> TurnRecord:
    return TurnRecord(
        turn_id="T-1",
        conversation_id=conversation_id,
        speaker="user",
        channel="voice",
        t_start=0.0,
        t_end=1.0,
        text=text,
        interrupted_at_fraction=None,
        latency_to_first_audio_ms=None,
        stt_mean_confidence=None,
        end_of_turn_mode="confident",
        bridge_source=None,
        bridge_text=None,
        task_id=None,
        user_valence=None,
        user_arousal=None,
        affect_conf=None,
        created_ts=1.0,
    )


def words(text: str, end_ts: float) -> list[Word]:
    tokens = text.split()
    ends = [end_ts - 0.2 * (len(tokens) - 1 - i) for i in range(len(tokens))]
    return [Word(text=t, start_ts=e - 0.2, end_ts=e) for t, e in zip(tokens, ends, strict=True)]


def tokens(text: str, end_ts: float, punctuation_lag_s: float = 0.0) -> list[Token]:
    """Returns Parakeet-style tokens of `text`.

    Each word is one leading-space token of 0.2 s, the last ending at `end_ts`, and each trailing
    punctuation mark is its own token stamped `punctuation_lag_s` after its word.
    """
    spoken = text.split()
    result: list[Token] = []
    for i, word in enumerate(spoken):
        end = end_ts - 0.2 * (len(spoken) - 1 - i)
        bare = word.rstrip(".,!?")
        result.append(Token(text=f" {bare}", start_ts=end - 0.2, end_ts=end, confidence=0.9))
        for mark in word[len(bare) :]:
            lag = end + punctuation_lag_s
            result.append(Token(text=mark, start_ts=lag, end_ts=lag + 0.08, confidence=0.9))
    return result
