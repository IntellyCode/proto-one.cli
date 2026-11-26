import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING

from loguru import logger

from jarvis.audio.transcription import Transcription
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
from jarvis.ids import new_id
from jarvis.turns.commit_sequence import CommitSequence
from jarvis.turns.final_slice import aligned_end, final_since, normalised, time_at
from jarvis.turns.pause_recorder import PauseRecorder
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.turns.turn_state_machine import PAUSED, TurnStateMachine

if TYPE_CHECKING:
    from jarvis.brain.reply import Reply


class UtteranceTracker:
    """The user's utterance, from its start to the commit of the reply System 1 builds on it.

    The utterance keeps its start, its VAD stop and the latest partial. The speech input's
    transcript starts as a task once `start_transcript` follows the VAD stop. Silence is clocked
    from the VAD stop alone: `start_silence_s` after it, `user_speaking` opens a pause in
    `user_paused`, takes that transcript, which covers the audio up to the stop, and sends the
    words said since the previous piece to the responder as the next piece, on their speaker
    runs, publishing `TurnProvisional` with the words after the last act turn. A pause with no
    new words sends nothing, and at `silent_close_s` an utterance that sent no piece is dropped. A
    speech start in a paused state closes the pause as resumed, publishes `TurnWithdrawn`, and the
    utterance goes on while the responder's generation runs on.

    The reply to the latest piece decides the pause. A speech sentence waiting in it commits the
    turn on the whole transcript; a reply of `<|nothing|>` or a tool call enters `user_thinking`
    and keeps the utterance open; the silence reaching `silent_close_s` commits whatever stands.
    A tool call the responder starts while the utterance is open calls the tracker's act: the
    words sent since the last written turn become a user turn of their own, written by the commit
    sequence, and the call answers that turn; `task_started` follows. The commit passes the whole
    transcript, where its unwritten words start and the latest act turn. `drop` abandons the
    utterance and publishes `TurnWithdrawn`.

    A pause opened while `transcription` is on sends its pieces to `Transcription.take` in place
    of the responder, whatever the mode is by the time the transcript arrives: a pasted piece
    counts as sent, and `flush_transcribed` pastes the words no piece carried as the mode ends,
    and at `silent_close_s` the final transcript's words that no piece carried go out as a last
    piece before the utterance is dropped. A piece that wakes Jarvis by name goes to the
    responder from the name's word on, and his turn starts there.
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
        task_started: Callable[[], None],
        bus: EventBus,
        now: Callable[[], float],
        transcription: Transcription | None = None,
    ):
        self._bus = bus
        self._now = now
        self._task_started = task_started
        self._start_silence_s = config.start_silence_s
        self._silent_close_s = config.silent_close_s
        self._machine = machine
        self._pause = pause
        self._commits = commits
        self._responder = responder
        self._runs = runs
        self._speech_in = speech_in
        self._transcription = transcription
        self._start_ts = 0.0
        self._vad_stop_ts: float | None = None
        self._partial: PartialTranscript | None = None
        self._final: FinalTranscript | None = None
        self._piece: asyncio.Future[Reply] | None = None
        self._split: list[str] = []
        self._sent: list[str] = []
        self._act_turn: str | None = None
        self._committed = False
        self._pasting = False
        self._acts: set[asyncio.Task[None]] = set()
        self._transcript: asyncio.Task[FinalTranscript] | None = None

    def begin(self, start_ts: float):
        """Starts a new utterance at `start_ts`."""
        self._start_ts = start_ts
        self._vad_stop_ts = None
        self._partial = None
        self._final = None
        self._piece = None
        self._split = []
        self._sent = []
        self._act_turn = None
        self._committed = False
        self._pasting = False
        self._transcript = None

    async def speech_started(self, onset_ts: float, now: float):
        """Enters `user_speaking` on a speech start at `onset_ts` outside the speaking states.

        From `idle` a new utterance begins; from a paused state the pause closes as resumed and
        the utterance goes on.
        """
        state = self._machine.state
        if state in PAUSED:
            self._withdrawn()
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

    async def open_pause(self, now: float):
        """Opens a pause and starts the reply once `start_silence_s` follows the VAD stop."""
        stop = self._vad_stop_ts
        if self._machine.state != "user_speaking" or stop is None:
            return
        if now - stop < self._start_silence_s:
            return
        self._pause.open(stop)
        self._machine.enter("user_paused", now)
        self._pasting = self._transcribing()
        try:
            final = await (self._transcript or self._read_transcript())
        except Exception:
            logger.exception("Transcript task failed; reading the transcript again")
            final = await self._speech_in.transcript()
        if not final.text.strip():
            return
        self._final = final
        self._runs.heard(final)
        self._send(final)

    def _send(self, final: FinalTranscript) -> bool:
        """Sends the words of `final` that earlier pieces did not carry as the next piece.

        Words align by their text against the words already sent, so a re-transcribed word that
        moved in time is sent once. Returns whether a piece went out.
        """
        now = normalised(final)
        end = aligned_end(self._sent, now)
        if end >= len(now):
            return False
        if self._pasting:
            start = self._transcription.take(final_since(final, time_at(final, end)))
            if start is None:
                self._sent = now
                return False
            self._pasting = False
            end += start
            self._split = now[:end]
        self._piece = self._responder.listen(
            self._runs.piece(final, time_at(final, end)), final.utterance_id, final.t_end, self._act
        )
        self._sent = now
        shown = final_since(final, time_at(final, aligned_end(self._split, now)))
        self._bus.publish(
            TurnProvisional(
                ts=self._now(),
                utterance_id=final.utterance_id,
                text=shown.text,
                end_ts=final.words[-1].end_ts if final.words else final.t_end,
            )
        )
        return True

    def _transcribing(self) -> bool:
        return self._transcription is not None and self._transcription.on

    async def flush_transcribed(self):
        """Pastes the open utterance's words that no piece carried, as transcription ends."""
        if self._machine.state != "user_speaking" and self._machine.state not in PAUSED:
            return
        self._pasting = True
        self._send(await self._speech_in.transcript())

    def drop(self):
        """Abandons the utterance's words and publishes `TurnWithdrawn` for them."""
        self._withdrawn()
        self._final = None
        self._piece = None

    def _withdrawn(self):
        if self._final is not None:
            self._bus.publish(
                TurnWithdrawn(ts=self._now(), utterance_id=self._final.utterance_id)
            )

    def _act(self) -> str | None:
        """Writes the words sent since the last written turn as an act turn and returns its id.

        Without such words the latest act turn answers, and None once the utterance committed.
        """
        final = self._final
        if self._committed or final is None:
            return None
        if aligned_end(self._split, self._sent) >= len(self._sent):
            return self._act_turn
        turn_id = new_id("T")
        since = time_at(final, aligned_end(self._split, normalised(final)))
        act = asyncio.create_task(self._commits.act(turn_id, final, since))
        self._acts.add(act)
        act.add_done_callback(self._acts.discard)
        self._split = list(self._sent)
        self._act_turn = turn_id
        self._task_started()
        return turn_id

    async def advance(self, now: float):
        """Commits the paused turn once its reply has speech waiting, or closes it after a silence.

        A reply of `<|nothing|>` or a tool call keeps the utterance open in `user_thinking`.
        """
        silent = now - (self._vad_stop_ts or now) >= self._silent_close_s
        piece = self._piece
        if piece is None:
            if silent:
                if self._pasting:
                    self._send(await self._speech_in.transcript())
                    if self._piece is not None:
                        return
                logger.info("Utterance with no words dropped after {:.1f} s", self._silent_close_s)
                self._speech_in.abandon()
                self._machine.enter("idle", now)
            return
        if not piece.done():
            return
        if piece.exception() is not None:
            logger.warning("The reply to the heard words failed: {}", piece.exception())
            self._piece = None
            return
        if self._send(self._final):
            return
        reply = piece.result()
        waiting = reply.speech_waiting
        if not silent and not waiting:
            if not reply.ready.is_set():
                return
            if reply.outcome in ("nothing", "tool"):
                if self._machine.state == "user_paused":
                    logger.info("Reply of {}: the utterance stays open", reply.outcome)
                    self._machine.enter("user_thinking", now)
                return
        logger.info("Pause commit: reply ready ({})", reply.outcome)
        final, act_turn = self._final, self._act_turn
        since = time_at(final, aligned_end(self._split, normalised(final)))
        self._final, self._piece, self._committed = None, None, True
        await self._commits.commit("confident", now, self._vad_stop_ts, final, since, act_turn)
        if not waiting:
            self._pause.answered()
