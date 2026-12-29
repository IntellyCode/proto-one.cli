from collections.abc import Callable
from typing import Any, Literal

from loguru import logger

from jarvis.bus import EventBus
from jarvis.contracts import (
    Channel,
    EndOfTurnMode,
    FinalTranscript,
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
    """Builds and writes the user and assistant turns.

    Each written turn is appended to the turn log and published as `TurnRecorded`. An assistant
    turn touches the conversation clock. Time comes from `now`.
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

    async def withhold(self, turns: list[TurnRecord]):
        """Marks the user `turns` off the record, which keeps them out of memory."""
        for turn in turns:
            await self._turns.set_off_record(turn.turn_id)

    def user(
        self,
        conversation_id: str,
        words: FinalTranscript | str,
        now: float,
        turn_id: str | None = None,
        mode: EndOfTurnMode | None = None,
        line_id: str | None = None,
    ) -> TurnRecord:
        """Returns the owner's user turn of `words`, for `write` to store.

        Args:
            conversation_id: The conversation the turn belongs to.
            words: The transcript of his speech, or the line he typed.
            now: When the turn is made, and for a typed line when it was said.
            turn_id: The id of the turn, a new one when None.
            mode: The end of turn that committed his speech, None for a typed line.
            line_id: The utterance id of a typed line.
        """
        turn = {
            "turn_id": turn_id or new_id("T"),
            "conversation_id": conversation_id,
            "speaker": "user",
            "source": "owner",
            "created_ts": now,
            "person_id": OWNER,
        }
        if isinstance(words, str):
            return TurnRecord(
                **turn,
                channel="text",
                t_start=now,
                t_end=now,
                text=words,
                end_of_turn_mode="text",
                utterance_id=line_id,
            )
        return TurnRecord(
            **turn,
            channel="voice",
            t_start=words.t_start,
            t_end=words.t_end,
            text=words.text,
            stt_mean_confidence=words.mean_confidence,
            end_of_turn_mode=mode,
            utterance_id=words.utterance_id,
            raw_text=words.raw_text,
            corrections=words.corrections,
        )

    async def write(self, record: TurnRecord):
        """Stores `record` and publishes it."""
        await self._turns.append(record)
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
        self._bus.publish(TurnRecorded(ts=self._now(), record=record))

    async def reply(
        self,
        results: list[SpokenResult],
        started_ts: float,
        last_word_end: float | None,
        end_of_turn_mode: EndOfTurnMode | None,
        failed: bool = False,
        channel: Channel | None = None,
        *,
        source: TurnSource,
        opener: str = "",
        **fields: Any,
    ) -> TurnRecord | None:
        """Writes and returns the assistant turn of the words heard in `results`.

        `channel` is the channel the reply was shown on; the turn carries the recorder's channel
        when it is None. Returns None when no words were heard. The latency runs from
        `last_word_end` to the first audio. A stopped result marks the turn interrupted, with mode
        `barge_in` when `end_of_turn_mode` is unset. A `failed` reply is written in every case, as
        interrupted. A result with a cut and `was_stopped` false is the reply's own cut: the turn
        keeps where the cut fell and reads `was_interrupted` false. Each spoken result that
        playback cut ends in `CUT_MARK` inside the turn's text, so the text shows where speech
        stopped. `source` is the turn's source. `opener` is the reflex opener's spoken text: the
        turn's `opener_text` holds the opener as heard at the start of the text, or None.
        """
        text = joined_text([_marked(r) for r in results if r.text_spoken])
        if not text and not failed:
            return None
        opener_text = _opener_text(text, opener) if opener and text else None
        stopped = failed or any(r.was_stopped for r in results)
        cut = next((r.cut for r in results if r.cut is not None), None)
        first_audio = min((r.first_audio_ts for r in results if r.first_audio_ts), default=None)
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
            t_end=max((r.finished_ts for r in results), default=now),
            text=text,
            was_interrupted=stopped,
            interrupted_at_fraction=cut.fraction_played if cut is not None else None,
            interrupted_clause_index=cut.clause_index if cut is not None else None,
            interrupted_clause_text=cut.clause_text if cut is not None else None,
            latency_to_first_audio_ms=latency_ms,
            end_of_turn_mode=end_of_turn_mode or mode,
            created_ts=now,
            opener_text=opener_text,
            **fields,
        )
        await self.write(record)
        return record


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
