import asyncio
import heapq
import itertools
from collections.abc import AsyncIterator, Awaitable

from jarvis.contracts import (
    AnswerUnit,
    Event,
    FinalTranscript,
    Heard,
    HeardRun,
    Notice,
    PlaybackCut,
    SpokenClause,
    SpokenResult,
    Token,
    TurnRecord,
    Word,
)
from jarvis.turns.notices import Notices

WORD_S = 0.1


class PlainMatcher:
    """`LexiconMatcher` that leaves the words as they are."""

    def correct_words(self, words: list[Word]) -> tuple[str, list]:
        """Returns the words joined as they came, with no corrections."""
        return " ".join(word.text for word in words), []


def addressed_by_comma(text: str) -> bool:
    """Stands in for the address classifier: a sentence opening with the name and a comma."""
    return text.startswith("[NAME],")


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
        self._speech_ids: dict[str, list[str]] = {}
        self._sounded: set[str] = set()
        self._cuts: dict[str, PlaybackCut] = {}
        self.said: list[str] = []
        self.stops = 0
        self.gap = False
        self.lead_s = 0.0
        self._played: list[str] = []

    async def say(self, clauses: AsyncIterator[SpokenClause], utterance_id: str) -> SpokenResult:
        """Plays each clause as it arrives, recording its text."""
        stop = self._stop
        texts = self._texts[utterance_id] = []
        ids = self._speech_ids[utterance_id] = []
        first_audio: list[float] = []

        async def play():
            async for clause in clauses:
                text = clause.text.strip()
                if stop.is_set() or not text:
                    continue
                self.said.append(text)
                texts.append(text)
                if clause.speech_id is not None:
                    ids.append(clause.speech_id)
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
        self._played = self._speech_ids.pop(utterance_id)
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
            played_ids=[] if stopped else list(dict.fromkeys(self._played)),
        )

    def unplayed_s(self) -> float:
        """Returns 0.0: the fake plays each clause at once."""
        return 0.0

    async def keep(self, text: str) -> None:
        """Keeps nothing."""


class EchoVoice:
    """Voice that speaks each answer unit as its own text and tags it `understatement`."""

    def __init__(self):
        self.last_humour_types: list[str] = []

    async def speak(self, units: AsyncIterator[AnswerUnit]) -> AsyncIterator[SpokenClause]:
        """Yields one clause per answer unit."""
        self.last_humour_types = []
        async for unit in units:
            self.last_humour_types.append("understatement")
            yield SpokenClause(text=unit.text, speech_id=unit.speech_id)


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
            yield SpokenClause(text=self.worded)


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

    `stop` ends the stream; `more` units follow `reply`. Each started piece is ready at once
    with `start_outcome`, or waits for the test when it is None.
    `listen` records each piece; `stop` counts and records the cut.
    """

    def __init__(self, clock: VirtualClock, reply: str):
        self._clock = clock
        self.reply = reply
        self.delay_s = 0.0
        self.calls: list[TurnRecord] = []
        self.speech_ends: list[float | None] = []
        self.anticipated: list[Heard] = []
        self.anticipated_audio: list[float] = []
        self.cuts: list[PlaybackCut | None] = []
        self.lines: list[str] = []
        self.started: list[FakeReply] = []
        self.start_outcome: str | None = "words"
        self.error: Exception | None = None
        self.injected: list[list[str]] = []
        self.heard = 0
        self.dropped = 0
        self.expected = 0
        self.drafts_dropped = 0
        self.failing = False
        self.conversations: list[str] = []
        self.inject_reply = reply
        self.speech_id: str | None = None
        self.more: list[str] = []
        self.stops = 0
        self.voice = EchoVoice()
        self._interrupted = asyncio.Event()
        self.notices: Notices | None = None
        self.rode: list[list[str]] = []
        self._news: list[Notice] = []

    def listen(self, heard: Heard, utterance_id: str, audio_end_ts: float):
        """Records the piece and the audio it covers, and returns the future of the started reply.

        With `notices` set, the reply carries the waiting notices, records their lines in `rode`
        and tells them, as a turn that commits.
        """
        self.anticipated.append(heard)
        self.anticipated_audio.append(audio_end_ts)
        if self.notices is not None:
            waiting = self.notices.waiting(self._clock.now())
            self.rode.append([notice.text for notice in waiting])
            if waiting:
                self._telling = asyncio.create_task(self.notices.told(waiting))
        reply = FakeReply()
        if self.start_outcome is not None:
            reply.mark_ready(self.start_outcome)
        self.started.append(reply)
        future: asyncio.Future[FakeReply] = asyncio.get_running_loop().create_future()
        future.set_result(reply)
        return future

    def lines_played(self, speech_ids: list[str]):
        """Records the speech ids of the lines that played in full."""
        self.lines.extend(speech_ids)

    def connection_line(self) -> str:
        """Returns the connection-trouble line."""
        return "The connection dropped."

    async def mind(
        self, turn: TurnRecord, speech_end_ts: float | None = None
    ) -> AsyncIterator[AnswerUnit]:
        """Records the call and streams `reply` as one answer unit."""
        self.calls.append(turn)
        self.speech_ends.append(speech_end_ts)
        async for unit in self._stream(self.reply):
            yield unit

    async def inject(self, conversation_id: str) -> AsyncIterator[AnswerUnit]:
        """Records the waiting lines and the conversation, and streams `inject_reply`."""
        self._news = self.notices.waiting(self._clock.now()) if self.notices else []
        self.injected.append([notice.text for notice in self._news])
        self.conversations.append(conversation_id)
        async for unit in self._stream(self.inject_reply):
            yield unit

    async def injection_heard(self):
        """Counts the heard turn and tells its notices."""
        self.heard += 1
        news, self._news = self._news, []
        if news:
            await self.notices.told(news)

    def expect_more(self):
        """Records that the owner speaks again during a draft."""
        self.expected += 1

    def drop_draft(self):
        """Records the dropped draft."""
        self.drafts_dropped += 1

    def drop_injection(self):
        """Counts the dropped turn, whose notices keep waiting."""
        self.dropped += 1
        self._news = []

    async def stop(self, cut: PlaybackCut | None = None):
        """Counts the stop, records the cut and ends the running stream."""
        self.stops += 1
        self.cuts.append(cut)
        self._interrupted.set()

    async def _stream(self, reply: str) -> AsyncIterator[AnswerUnit]:
        interrupted = self._interrupted = asyncio.Event()
        if self.delay_s:
            await first(self._clock.sleep(self.delay_s), interrupted.wait())
        if not interrupted.is_set() and reply:
            yield AnswerUnit(text=reply, speech_id=self.speech_id)
            for text in self.more:
                yield AnswerUnit(text=text, speech_id=self.speech_id)
        if self.error is not None:
            raise self.error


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

    async def set_off_record(self, turn_id: str) -> bool:
        """Marks turn `turn_id` off the record."""
        for index, record in enumerate(self.records):
            if record.turn_id == turn_id:
                self.records[index] = record.model_copy(update={"off_record": True})
        return True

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


class FakeNoticeStore:
    """In-memory notice store."""

    def __init__(self):
        self.stored: list[str] = []
        self.told_so_far: set[str] = set()

    async def post(self, notice: Notice) -> bool:
        """Stores the key unless it is told."""
        self.stored.append(notice.key)
        return notice.key not in self.told_so_far

    async def waiting(self) -> list[Notice]:
        """Returns no stored notices."""
        return []

    async def told(self, keys: list[str]):
        """Records the told keys."""
        self.told_so_far.update(keys)

    async def told_keys(self, keys: list[str]) -> set[str]:
        """Returns the told keys among `keys`."""
        return self.told_so_far & set(keys)


class FakeNotices:
    """The notices a responder test leaves waiting."""

    def __init__(self):
        self.items: list[Notice] = []
        self.told_keys_so_far: list[str] = []

    def add(self, key: str, text: str, kind: str = "status"):
        """Leaves a notice waiting."""
        self.items.append(Notice(ts=0.0, key=key, kind=kind, text=text))

    def waiting(self, now: float) -> list[Notice]:
        """Returns the waiting notices."""
        return list(self.items)

    async def told(self, notices: list[Notice]):
        """Records the keys and stops their notices waiting."""
        keys = [notice.key for notice in notices]
        self.told_keys_so_far.extend(keys)
        self.items = [notice for notice in self.items if notice.key not in keys]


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


def notice(kind: str, now: float, key: str = "S-1") -> Notice:
    text = (
        "[Session build]: finished all its work."
        if kind == "session"
        else "[Context]: The reload succeeded."
    )
    return Notice(ts=now, key=key, kind=kind, text=text, expires_ts=now + 600)


def turn(conversation_id: str, text: str = "hello") -> TurnRecord:
    return TurnRecord(
        turn_id="T-1",
        conversation_id=conversation_id,
        speaker="user",
        source="owner",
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
