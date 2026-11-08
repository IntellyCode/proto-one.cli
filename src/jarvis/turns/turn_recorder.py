from collections import deque
from collections.abc import Callable
from typing import Any, Literal

from jarvis.bus import EventBus
from jarvis.contracts import (
    EndOfTurnMode,
    FinalTranscript,
    PresenceRollup,
    SpokenResult,
    TurnRecord,
    TurnRecorded,
)
from jarvis.ids import new_id
from jarvis.memory.turn_log import TurnLog
from jarvis.turns.conversation_clock import ConversationClock


class TurnRecorder:
    """Writes the user and assistant turns.

    Each turn touches the conversation clock, is appended to the turn log, joins the last two
    turns and is published as `TurnRecorded`. User turns carry the affect of the latest presence
    rollup. Time comes from `now`.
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
        self.rollup: PresenceRollup | None = None

    @property
    def recent(self) -> list[TurnRecord]:
        """The last two turns written, oldest first."""
        return list(self._recent)

    async def conversation(self, now: float) -> str:
        """Returns the id of the conversation a turn at `now` belongs to, touching the clock."""
        return await self._clock.touch(now)

    async def voice_user(
        self, turn_id: str, mode: EndOfTurnMode, final: FinalTranscript
    ) -> TurnRecord:
        """Writes and returns the user turn `turn_id` spoken as `final`.

        The turn carries the corrected text, the raw heard text, the corrections and the
        utterance id of `final`.
        """
        record = TurnRecord(
            turn_id=turn_id,
            conversation_id=await self._clock.touch(self._now()),
            speaker="user",
            channel="voice",
            t_start=final.t_start,
            t_end=final.t_end,
            text=final.text,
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
            raw_text=final.raw_text,
            corrections=final.corrections,
        )
        await self._append(record)
        return record

    async def text_user(self, text: str, now: float) -> TurnRecord:
        """Writes and returns the user turn of `text` typed at `now`."""
        record = TurnRecord(
            turn_id=new_id("T"),
            conversation_id=await self._clock.touch(now),
            speaker="user",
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
        **fields: Any,
    ):
        """Writes the assistant turn of the words heard in `results`; nothing when none were.

        `filler` is a floor-taking line played before `results`: its words stay out of the turn's
        text, and its audio counts toward the turn's span. The latency runs from `last_word_end`
        to the first audio. A stopped result marks the turn interrupted, with mode `barge_in` when
        `end_of_turn_mode` is unset. A `failed` reply is written in every case, as interrupted.
        """
        text = " ".join(r.text_spoken for r in results if r.text_spoken)
        if not text and not failed:
            return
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
            channel=self._channel,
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
            **fields,
        )
        await self._append(record)

    def _affect(self) -> dict[str, float | None]:
        rollup = self.rollup
        return {
            "user_valence": rollup.mean_valence if rollup is not None else None,
            "user_arousal": rollup.mean_arousal if rollup is not None else None,
            "affect_conf": None,
        }

    async def _append(self, record: TurnRecord):
        await self._turns.append(record)
        self._recent.append(record)
        self._bus.publish(TurnRecorded(ts=self._now(), record=record))
