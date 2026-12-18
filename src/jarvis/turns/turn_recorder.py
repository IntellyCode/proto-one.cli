from collections import deque
from collections.abc import Callable
from typing import Any, Literal

from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import (
    Channel,
    EndOfTurnMode,
    FinalTranscript,
    Heard,
    HeardRun,
    SpokenResult,
    TurnRecord,
    TurnRecorded,
    TurnSource,
)
from jarvis.ids import new_id
from jarvis.memory.person_store import OWNER
from jarvis.memory.turn_log import TurnLog
from jarvis.speech.joined_text import joined_text
from jarvis.turns.conversation_clock import ConversationClock

CUT_MARK = "…"


class TurnRecorder:
    """Writes the user and assistant turns.

    Each turn touches the conversation clock, is appended to the turn log, joins the last two
    turns and is published as `TurnRecorded`. Time comes from `now`.
    """

    def __init__(
        self,
        turns: TurnLog,
        bus: EventBus,
        clock: ConversationClock,
        channel: Literal["voice", "text"],
        now: Callable[[], float],
    ):
        self._turns = turns
        self._bus = bus
        self._clock = clock
        self._channel = channel
        self._now = now
        self._recent: deque[TurnRecord] = deque(maxlen=2)

    @property
    def recent(self) -> list[TurnRecord]:
        """The last two turns written, oldest first."""
        return list(self._recent)

    async def withhold(self, turns: list[TurnRecord]):
        """Marks the user `turns` off the record, which keeps them out of memory."""
        for turn in turns:
            await self._turns.set_off_record(turn.turn_id)

    async def conversation(self, now: float) -> str:
        """Returns the id of the conversation a turn at `now` belongs to, touching the clock."""
        return await self._clock.touch(now)

    async def voice_user(
        self,
        turn_id: str,
        mode: EndOfTurnMode | None,
        final: FinalTranscript,
        heard: Heard,
        *,
        utterance_open: bool = False,
    ) -> list[TurnRecord]:
        """Writes and returns one user turn per run of `heard`, the runs of `final`, in order.

        `utterance_open` marks each `TurnRecorded` as leaving the utterance open.

        `mode` is the end of turn that committed the speech, None for speech held during a reply.
        Each turn carries its run's person, text and span and the utterance id of `final`; the
        last is turn `turn_id`. A single run carries the raw heard text and the corrections of
        `final`; each run of several carries the raw text of its words and the corrections
        within its span.
        """
        records = self._voice_records(
            turn_id, mode, final, heard, await self._clock.touch(self._now())
        )
        for record in records:
            await self._append(record, utterance_open)
        return records

    async def voice_preview(
        self,
        turn_id: str,
        mode: EndOfTurnMode | None,
        final: FinalTranscript,
        heard: Heard,
    ) -> TurnRecord:
        """Returns user turn `turn_id` as `voice_user` writes it for `heard`, with no write."""
        records = self._voice_records(
            turn_id, mode, final, heard, await self._clock.touch(self._now())
        )
        return records[-1]

    def _voice_records(
        self,
        turn_id: str,
        mode: EndOfTurnMode | None,
        final: FinalTranscript,
        heard: Heard,
        conversation_id: str,
    ) -> list[TurnRecord]:
        records = []
        for index, run in enumerate(heard.runs):
            whole = len(heard.runs) == 1
            spoken = [w for w in final.words if run.start_ts <= w.start_ts < run.end_ts]
            record = TurnRecord(
                turn_id=turn_id if index == len(heard.runs) - 1 else new_id("T"),
                conversation_id=conversation_id,
                speaker="user",
                source="owner",
                channel="voice",
                t_start=run.start_ts,
                t_end=run.end_ts,
                text=run.text,
                interrupted_at_fraction=None,
                latency_to_first_audio_ms=None,
                stt_mean_confidence=final.mean_confidence,
                end_of_turn_mode=mode,
                bridge_source=None,
                bridge_text=None,
                task_id=None,
                **self._affect(),
                created_ts=self._now(),
                utterance_id=final.utterance_id,
                raw_text=final.raw_text if whole else " ".join(w.text for w in spoken),
                corrections=final.corrections
                if whole
                else [c for c in final.corrections if run.start_ts <= c.start_ts < run.end_ts],
                person_id=run.person_id,
                off_record=False,
            )
            records.append(record)
        return records

    async def text_user(self, text: str, now: float, utterance_id: str | None = None) -> TurnRecord:
        """Writes and returns the owner's user turn of `text` typed at `now`, of `utterance_id`."""
        record = TurnRecord(
            turn_id=new_id("T"),
            conversation_id=await self._clock.touch(now),
            speaker="user",
            source="owner",
            channel="text",
            t_start=now,
            t_end=now,
            text=text,
            interrupted_at_fraction=None,
            latency_to_first_audio_ms=None,
            stt_mean_confidence=None,
            end_of_turn_mode="text",
            bridge_source=None,
            bridge_text=None,
            task_id=None,
            **self._affect(),
            created_ts=now,
            utterance_id=utterance_id,
            person_id=OWNER,
            off_record=False,
        )
        await self._append(record)
        return record

    async def heard_user(self, turn_id: str, run: HeardRun) -> TurnRecord:
        """Writes and returns user turn `turn_id` of `run`'s person, text and span, by voice."""
        record = TurnRecord(
            turn_id=turn_id,
            conversation_id=await self._clock.touch(self._now()),
            speaker="user",
            source="owner",
            channel="voice",
            t_start=run.start_ts,
            t_end=run.end_ts,
            text=run.text,
            interrupted_at_fraction=None,
            latency_to_first_audio_ms=None,
            stt_mean_confidence=None,
            end_of_turn_mode=None,
            bridge_source=None,
            bridge_text=None,
            task_id=None,
            **self._affect(),
            created_ts=self._now(),
            person_id=run.person_id,
            off_record=False,
        )
        await self._append(record)
        return record

    async def reply(
        self,
        results: list[SpokenResult],
        started_ts: float,
        last_word_end: float | None,
        end_of_turn_mode: EndOfTurnMode | None,
        filler: SpokenResult | None = None,
        failed: bool = False,
        channel: Channel | None = None,
        *,
        source: TurnSource,
        opener: str = "",
        **fields: Any,
    ) -> TurnRecord | None:
        """Writes and returns the assistant turn of the words heard in `results`.

        `channel` is the channel the reply was shown on; the turn carries the recorder's
        channel when it is None. Returns None when no words were heard. `filler` is a
        floor-taking line played before `results`: its words stay out of the turn's text, and its
        audio counts toward the turn's span. The latency runs from `last_word_end` to the first
        audio. A stopped result marks the turn interrupted, with mode `barge_in` when
        `end_of_turn_mode` is unset. A `failed` reply is written in every case, as interrupted.
        A result with a cut and `was_stopped` false is the reply's own cut: the turn keeps where
        the cut fell and reads `was_interrupted` false. Each spoken result that playback cut ends
        in `CUT_MARK` inside the turn's text, so the text shows where speech stopped. `source`
        is the turn's source. `opener` is the reflex opener's spoken text: the turn's
        `opener_text` holds the opener as heard at the start of the text, or None.
        """
        text = joined_text([_marked(r) for r in results if r.text_spoken])
        if not text and not failed:
            return None
        opener_text = _opener_text(text, opener) if opener and text else None
        stopped = failed or any(r.was_stopped for r in results)
        cut = next((r.cut for r in results if r.cut is not None), None)
        timed = [*results, filler] if filler is not None else results
        first_audio = min((r.first_audio_ts for r in timed if r.first_audio_ts), default=None)
        mode = "barge_in" if stopped and not failed else None
        latency_ms = None
        if first_audio is not None and last_word_end is not None:
            latency_ms = (first_audio - last_word_end) * 1000
        now = self._now()
        record = TurnRecord(
            turn_id=new_id("T"),
            conversation_id=await self._clock.touch(now),
            speaker="assistant",
            source=source,
            channel=channel or self._channel,
            t_start=first_audio or started_ts,
            t_end=max((r.finished_ts for r in timed), default=now),
            text=text,
            was_interrupted=stopped,
            interrupted_at_fraction=cut.fraction_played if cut is not None else None,
            interrupted_clause_index=cut.clause_index if cut is not None else None,
            interrupted_clause_text=cut.clause_text if cut is not None else None,
            latency_to_first_audio_ms=latency_ms,
            stt_mean_confidence=None,
            end_of_turn_mode=end_of_turn_mode or mode,
            user_valence=None,
            user_arousal=None,
            affect_conf=None,
            created_ts=now,
            off_record=False,
            opener_text=opener_text,
            **fields,
        )
        await self._append(record)
        return record

    def _affect(self) -> dict[str, float | None]:
        return {"user_valence": None, "user_arousal": None, "affect_conf": None}

    async def _append(self, record: TurnRecord, utterance_open: bool = False):
        await self._turns.append(record)
        self._recent.append(record)
        logger.debug(
            "Turn recorded: turn={} conv={} speaker={} person_id={} addressee_id={} "
            "latency_to_first_audio_ms={}",
            record.turn_id,
            record.conversation_id,
            record.speaker,
            record.person_id,
            record.addressee_id,
            record.latency_to_first_audio_ms,
        )
        self._bus.publish(
            TurnRecorded(ts=self._now(), record=record, utterance_open=utterance_open)
        )


def _marked(result: SpokenResult) -> str:
    return f"{result.text_spoken}{CUT_MARK}" if result.cut is not None else result.text_spoken


def _opener_text(text: str, opener: str) -> str | None:
    """Returns the opener as heard at the start of `text`, or None when `text` does not start so.

    The whole opener is returned when `text` starts with it. When playback cut inside the opener,
    the heard part of the opener is returned. Whitespace is compared word by word.
    """
    heard = " ".join(text.removesuffix(CUT_MARK).split())
    words = " ".join(opener.split())
    if heard.startswith(words):
        return opener
    if words.startswith(heard):
        return heard
    logger.warning("Opener not heard at the start of the reply: opener={!r}", opener)
    return None
