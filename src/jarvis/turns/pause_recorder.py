import asyncio
from typing import Any, Literal

from loguru import logger

from jarvis.config.turns_config import TurnsConfig
from jarvis.contracts import EndOfTurnMode, PauseRecord, SpeechInputPort, Token
from jarvis.ids import new_id
from jarvis.memory.pause_log import PauseLog
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.pause_audio_store import PauseAudioStore

PAUSE_AUDIO_S = 8.0


class PauseRecorder:
    """The record of each pause, from its onset to the pause log.

    A pause collects one entry per tick and one copy of the utterance's tokens. A resumed pause is
    written to the pause log when it closes. A committed pause waits for `window_ms` after the
    commit and for the answer to begin: the answer's first sample played meanwhile marks it
    `censored`, a resume inside the window writes it as `committed_then_resumed` with the resume
    time as its end, and once both have passed it is written as `committed`. The user taking the
    turn back before the answer has begun, at any time, writes it as an uncensored
    `committed_then_resumed`, a false commit. Each record carries `mode`, `rule_version` and, when
    `store_audio` is on or the mode is `patient`, the path of its last 8 s of audio.
    """

    def __init__(
        self,
        config: TurnsConfig,
        speech_in: SpeechInputPort | None,
        pauses: PauseLog,
        clock: ConversationClock,
        audio_store: PauseAudioStore | None,
        window_ms: float,
    ):
        self._eot = config.eot
        self._speech_in = speech_in
        self._pauses = pauses
        self._clock = clock
        self._audio_store = audio_store
        self._window_ms = window_ms
        self._pause_id: str | None = None
        self._started_ts = 0.0
        self._ticks: list[dict[str, Any]] = []
        self._tokens: list[dict[str, Any]] = []
        self._committed: PauseRecord | None = None
        self._answered = False

    @property
    def started_ts(self) -> float:
        """The VAD stop that opened the current pause."""
        return self._started_ts

    @property
    def n_ticks(self) -> int:
        """The number of ticks recorded for the current pause."""
        return len(self._ticks)

    def open(self, started_ts: float):
        """Starts a new pause at the VAD stop `started_ts`."""
        self._pause_id = new_id("P")
        self._started_ts = started_ts
        self._ticks = []
        self._tokens = []
        self._answered = False

    def tick(self, entry: dict[str, Any], tokens: list[Token] | None = None):
        """Appends one tick's inputs and verdict and extends the utterance's token copy."""
        if tokens is not None and len(tokens) > len(self._tokens):
            self._tokens.extend(token.model_dump() for token in tokens[len(self._tokens) :])
        self._ticks.append(entry)

    async def close(
        self,
        now: float,
        verdict: Literal["commit", "resume"],
        mode: EndOfTurnMode | None,
        turn_id: str | None,
        outcome: Literal["committed", "user_resumed"],
    ):
        """Closes the current pause at `now`; a commit waits for its resume window."""
        audio = self._speech_in.recent_audio(PAUSE_AUDIO_S)
        pause_id, self._pause_id = self._pause_id, None
        audio_path = None
        if self._audio_store is not None and (self._eot.store_audio or self._eot.mode == "patient"):
            audio_path = await asyncio.to_thread(self._audio_store.save, pause_id, audio)
        if self._ticks:
            self._ticks[0]["tokens"] = self._tokens
        record = PauseRecord(
            pause_id=pause_id,
            conversation_id=await self._clock.touch(now),
            turn_id=turn_id,
            started_ts=self._started_ts,
            ended_ts=now,
            verdict=verdict,
            end_of_turn_mode=mode,
            ticks=self._ticks,
            outcome=outcome,
            mode=self._eot.mode,
            rule_version=self._eot.rule_version,
            audio_path=audio_path,
        )
        if verdict == "commit":
            self._committed = record
        else:
            await self._pauses.append(record)

    def answered(self):
        """Records that the answer to the committed turn has begun."""
        self._answered = True

    async def watch(self, now: float, playing: bool):
        """Writes the committed pause once its window and the answer's start have passed.

        Censors it while `playing`, and logs the time from the commit to the first tick that
        finds the answer playing.
        """
        record = self._committed
        if record is None:
            return
        if self._answered and (now - record.ended_ts) * 1000 >= self._window_ms:
            self._committed = None
            await self._pauses.append(record)
        elif playing:
            if not record.censored:
                logger.info(
                    "Reply audio {:.2f} s after the owner's turn ended", now - record.ended_ts
                )
            record.censored = True

    async def resume(self, now: float) -> bool:
        """Writes the committed pause as resumed at `now` when inside its window.

        Returns whether it was.
        """
        record = self._committed
        if record is None or (now - record.ended_ts) * 1000 > self._window_ms:
            return False
        await self._resumed(record, now, record.censored)
        return True

    async def taken_back(self, now: float):
        """Writes the committed pause as resumed when the user takes the turn back at `now`.

        Inside the window it is a resume; before the answer has begun it is an uncensored false
        commit; otherwise the pause stays as it is.
        """
        record = self._committed
        if record is None:
            return
        if (now - record.ended_ts) * 1000 <= self._window_ms:
            await self._resumed(record, now, record.censored)
        elif not self._answered:
            logger.info("False commit: speech {:.2f} s after the commit", now - record.ended_ts)
            await self._resumed(record, now, False)

    async def _resumed(self, record: PauseRecord, now: float, censored: bool):
        self._committed = None
        update = {"outcome": "committed_then_resumed", "ended_ts": now, "censored": censored}
        await self._pauses.append(record.model_copy(update=update))
