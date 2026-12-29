import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING

from loguru import logger

from jarvis.bus import EventBus
from jarvis.config.turns_config import TurnsConfig
from jarvis.contracts import (
    FinalTranscript,
    PartialTranscript,
    ResponderPort,
    SpeechInputPort,
    TurnProvisional,
    TurnWithdrawn,
)
from jarvis.turns.final_words import line_of, normalised
from jarvis.turns.turn_state_machine import PAUSED, TurnStateMachine

if TYPE_CHECKING:
    from jarvis.brain.generation import Generation


class UtteranceTracker:
    """The owner's utterance, from its start to the commit of the reply System 1 builds on it.

    At each pause, `start_silence_s` after the VAD stop, the whole utterance goes to the
    responder as a draft when its words differ from the draft's. The turn commits once a sentence
    or a tool call waits in the draft and the silence reaches `commit_silence_s`, or at
    `silent_close_s`: `advance` then returns the final transcript and its draft. A `<|nothing|>`
    draft keeps it open. `take` ends the paused turn at once. `drop` abandons the utterance and
    its draft. An utterance that closes unanswered publishes `TurnWithdrawn`, dropped, which
    takes its words off the screen. `unsure_confidence` is the word confidence below which a word
    is unsure.
    """

    def __init__(
        self,
        config: TurnsConfig,
        machine: TurnStateMachine,
        responder: ResponderPort,
        unsure_confidence: float,
        speech_in: SpeechInputPort | None,
        bus: EventBus,
        now: Callable[[], float],
    ):
        self._bus = bus
        self._now = now
        self._start_silence_s = config.start_silence_s
        self._silent_close_s = config.silent_close_s
        self._commit_silence_s = config.commit_silence_s
        self._machine = machine
        self._responder = responder
        self._unsure = unsure_confidence
        self._speech_in = speech_in
        self._start_ts = 0.0
        self._vad_stop_ts: float | None = None
        self._final: FinalTranscript | None = None
        self._draft: Generation | None = None
        self._sent: list[str] = []
        self._heard = False
        self._id = ""
        self._transcript: asyncio.Task[FinalTranscript] | None = None

    @property
    def start_ts(self) -> float:
        """When the utterance began."""
        return self._start_ts

    @property
    def stop_ts(self) -> float | None:
        """The VAD stop the utterance rests at, None while he speaks."""
        return self._vad_stop_ts

    @property
    def words(self) -> bool:
        """Whether the utterance holds words so far."""
        return self._heard or self._final is not None

    def hear(self, partial: PartialTranscript):
        """Notes a partial transcript of the utterance."""
        self._id = partial.utterance_id
        self._heard = self._heard or bool(partial.text.strip())

    def take(self) -> FinalTranscript | None:
        """Returns the transcript of the paused turn, which commits now, or None without words."""
        final, self._final, self._draft = self._final, None, None
        return final

    def begin(self, start_ts: float):
        """Starts a new utterance at `start_ts`."""
        self._start_ts = start_ts
        self._vad_stop_ts = None
        self._final = None
        self._draft = None
        self._sent = []
        self._heard = False
        self._id = ""
        self._transcript = None

    def speech_started(self, onset_ts: float, now: float):
        """Enters `user_speaking` on a speech start at `onset_ts` outside the speaking states.

        From `idle` a new utterance begins; from a paused state the pause ends and the utterance
        goes on.
        """
        state = self._machine.state
        if state in PAUSED:
            self._responder.expect_more()
            self._withdrawn()
            logger.debug("Pause resumed: at={:.2f} start_ts={:.2f}", now, self._start_ts)
        elif state == "idle":
            self.begin(onset_ts)
        self._vad_stop_ts = None
        self._transcript = None
        self._machine.enter("user_speaking", now)

    def stopped(self, offset_ts: float):
        """Records the VAD stop at `offset_ts` while the user is speaking."""
        if self._machine.state == "user_speaking":
            self._vad_stop_ts = offset_ts
            self._transcript = None

    def start_transcript(self, stop_ts: float):
        """Starts the transcript task when the VAD stop `stop_ts` is the current stop."""
        if (
            self._machine.state == "user_speaking"
            and self._vad_stop_ts == stop_ts
            and self._transcript is None
        ):
            self._transcript = self._read_transcript()

    def _read_transcript(self) -> asyncio.Task[FinalTranscript]:
        logger.debug("Transcript started: vad_stop={} at={:.2f}", self._vad_stop_ts, self._now())
        task = asyncio.ensure_future(self._speech_in.transcript())
        task.add_done_callback(lambda done: done.cancelled() or done.exception())
        return task

    async def open_pause(self, now: float, draft: bool = True):
        """Opens a pause `start_silence_s` after the VAD stop and reads the transcript.

        With `draft`, System 1 starts on it.
        """
        stop = self._vad_stop_ts
        if self._machine.state != "user_speaking" or stop is None:
            return
        if now - stop < self._start_silence_s:
            return
        self._machine.enter("user_paused", now)
        try:
            final = await (self._transcript or self._read_transcript())
        except Exception:
            logger.exception("Transcript task failed; reading the transcript again")
            final = await self._speech_in.transcript()
        logger.debug(
            "Transcript read: utt={} words={} at={:.2f} text={!r}",
            final.utterance_id,
            len(final.words),
            self._now(),
            final.text,
        )
        if not final.text.strip():
            return
        self._final = final
        if draft:
            self._send(final)

    def _send(self, final: FinalTranscript) -> bool:
        """Sends `final` as the draft when its words differ from the one sent.

        Words compare lower-cased, by their letters and digits. Returns whether it sent.
        """
        now = [word for word in normalised(final) if word]
        if now == self._sent:
            return False
        self._draft = self._responder.listen(
            line_of(final, self._unsure), final.utterance_id, final.t_end
        )
        logger.debug(
            "System 1 started: utt={} words={} at={:.2f}",
            final.utterance_id,
            len(now),
            self._now(),
        )
        self._sent = now
        self._bus.publish(
            TurnProvisional(
                ts=self._now(),
                utterance_id=final.utterance_id,
                text=final.text,
                end_ts=final.words[-1].end_ts if final.words else final.t_end,
            )
        )
        return True

    def drop(self):
        """Abandons the utterance's words and publishes `TurnWithdrawn` for them."""
        self._responder.drop_draft()
        self._withdrawn(dropped=True)
        self._final = None
        self._draft = None

    def _withdrawn(self, dropped: bool = False):
        """Publishes that the words shown of the utterance are withdrawn, or left for good."""
        utterance_id = self._final.utterance_id if self._final else self._id if dropped else ""
        if utterance_id:
            self._bus.publish(
                TurnWithdrawn(ts=self._now(), utterance_id=utterance_id, dropped=dropped)
            )

    def advance(self, now: float) -> "tuple[FinalTranscript, Generation] | None":
        """Returns the final transcript and draft of the paused turn once it commits, else None.

        The turn commits once its draft has speech waiting or reached a tool call.

        A draft of `<|nothing|>` keeps the utterance open in `user_thinking`; the silence reaching
        `silent_close_s` commits it or, with no draft sent, drops it.
        """
        silence_s = now - (self._vad_stop_ts or now)
        silent = silence_s >= self._silent_close_s
        reply = self._draft
        if reply is None:
            if silent:
                logger.debug(
                    "Silent close: start_ts={:.2f} silence_s={:.2f} silent_close_s={}",
                    self._start_ts,
                    silence_s,
                    self._silent_close_s,
                )
                self._speech_in.abandon()
                self._responder.drop_draft()
                self._withdrawn(dropped=True)
                self._machine.enter("idle", now)
            return None
        if self._send(self._final):
            return None
        waiting = reply.speech_waiting
        if not silent and not waiting:
            if reply.outcome is None:
                return None
            if reply.outcome == "nothing":
                if self._machine.state == "user_paused":
                    logger.debug(
                        "Pause held open: utt={} outcome={} silence_s={:.2f} start_silence_s={}",
                        self._final.utterance_id,
                        reply.outcome,
                        silence_s,
                        self._start_silence_s,
                    )
                    self._machine.enter("user_thinking", now)
                return None
        if silence_s < self._commit_silence_s:
            return None
        logger.debug(
            "Pause commit: utt={} outcome={} waiting={} silence_s={:.2f} silent_close_s={}",
            self._final.utterance_id,
            reply.outcome,
            waiting,
            silence_s,
            self._silent_close_s,
        )
        final = self._final
        self._final, self._draft = None, None
        return final, reply
