import asyncio
from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.brain.reply import Reply
from jarvis.config.turns_config import TurnsConfig
from jarvis.contracts import (
    FinalTranscript,
    Heard,
    PartialTranscript,
    ResponderPort,
    SpeechInputPort,
)
from jarvis.turns.commit_sequence import CommitSequence
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.turn_state_machine import PAUSED, TurnStateMachine


async def _no_target(final: FinalTranscript, heard: Heard) -> str | None:
    return None


class UtteranceTracker:
    """The user's utterance, from its start to the reply System 1 starts at its pause.

    The utterance keeps its start, its VAD stop and the latest partial. The speech input's
    transcript starts as a task once `start_transcript` follows the VAD stop. Silence is clocked
    from the VAD stop alone: `start_silence_s` after it, `user_speaking` opens a pause in
    `user_paused`, takes that transcript, which covers the audio up to the stop, and starts the
    responder's reply on its speaker runs. A speech start or a later stop discards the task's
    result. Once the reply is ready, words or a held tool call commit the turn on that
    transcript; a reply of `<|nothing|>` enters `user_thinking` and keeps the utterance open,
    and the silence reaching `silent_close_s` commits it, the reply still `<|nothing|>`. A reply
    that commits on a held tool call or on `<|nothing|>` has begun its answer at the commit, so
    speech after it follows the speaking states' rules; after a commit on words, speech before
    the first audio resumes the turn. While a worker view is open, a pause whose
    speech is the owner's own and does not address Jarvis by name goes to that worker through
    `to_worker` and starts no reply. A pause whose transcript holds no words starts nothing,
    and at `silent_close_s` the utterance is dropped. A speech start in a paused state withdraws
    the reply, writes the pause as resumed and the utterance goes on.
    """

    def __init__(
        self,
        config: TurnsConfig,
        machine: TurnStateMachine,
        pause: PauseRecorder,
        commits: CommitSequence,
        responder: ResponderPort,
        runs: SpeakerRuns,
        speech_in: SpeechInputPort | None,
        worker_target: Callable[[FinalTranscript, Heard], Awaitable[str | None]] = _no_target,
    ):
        self._worker_target = worker_target
        self._start_silence_s = config.start_silence_s
        self._silent_close_s = config.silent_close_s
        self._machine = machine
        self._pause = pause
        self._commits = commits
        self._responder = responder
        self._runs = runs
        self._speech_in = speech_in
        self._start_ts = 0.0
        self._vad_stop_ts: float | None = None
        self._partial: PartialTranscript | None = None
        self._final: FinalTranscript | None = None
        self._reply: Reply | None = None
        self._transcript: asyncio.Task[FinalTranscript] | None = None

    def begin(self, start_ts: float):
        """Starts a new utterance at `start_ts`."""
        self._start_ts = start_ts
        self._vad_stop_ts = None
        self._partial = None
        self._final = None
        self._reply = None
        self._transcript = None

    async def speech_started(self, onset_ts: float, now: float):
        """Enters `user_speaking` on a speech start at `onset_ts` outside the speaking states.

        From `idle` a new utterance begins; from a paused state the reply is withdrawn, the pause
        closes as resumed and the utterance goes on.
        """
        state = self._machine.state
        if state in PAUSED:
            self._responder.withdraw()
            self._final = None
            self._reply = None
            logger.info("Pause resume: the speaker went on")
            await self._pause.close(now, "resume", None, None, "user_resumed")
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
        task = asyncio.ensure_future(self._speech_in.transcript())
        task.add_done_callback(lambda done: done.cancelled() or done.exception())
        return task

    def heard(self, partial: PartialTranscript):
        """Keeps the latest partial."""
        self._partial = partial

    async def close_unanswered(self) -> FinalTranscript | None:
        """Withdraws the reply and closes the utterance; returns its words, or None without any."""
        self._responder.withdraw()
        final = self._final or await self._speech_in.transcript()
        self._speech_in.close(final)
        self.begin(self._start_ts)
        return final if final.text.strip() else None

    async def open_pause(self, now: float):
        """Opens a pause and starts the reply once `start_silence_s` follows the VAD stop."""
        stop = self._vad_stop_ts
        if self._machine.state != "user_speaking" or stop is None:
            return
        if now - stop < self._start_silence_s:
            return
        self._pause.open(stop)
        self._machine.enter("user_paused", now)
        try:
            final = await (self._transcript or self._read_transcript())
        except Exception:
            logger.exception("Transcript task failed; reading the transcript again")
            final = await self._speech_in.transcript()
        if not final.text.strip():
            return
        heard = self._runs.heard(final)
        task_id = await self._worker_target(final, heard)
        if task_id is not None:
            await self._commits.to_worker(final, heard, task_id)
            return
        self._final = final
        self._reply = self._responder.anticipate(heard, final.t_end)

    async def advance(self, now: float):
        """Commits the paused turn once its reply is ready, or closes it after a silence."""
        silent = now - (self._vad_stop_ts or now) >= self._silent_close_s
        reply = self._reply
        if reply is None:
            if silent:
                logger.info("Utterance with no words dropped after {:.1f} s", self._silent_close_s)
                self._speech_in.abandon()
                self._machine.enter("idle", now)
            return
        if not reply.ready.is_set():
            return
        if reply.outcome == "nothing" and not silent:
            if self._machine.state == "user_paused":
                logger.info("Reply of nothing: the utterance stays open")
                self._machine.enter("user_thinking", now)
            return
        logger.info("Pause commit: reply ready ({})", reply.outcome)
        final, self._final, self._reply = self._final, None, None
        await self._commits.commit("confident", now, self._vad_stop_ts, final)
        if reply.outcome != "words":
            self._pause.answered()
