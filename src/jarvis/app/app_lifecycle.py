import asyncio
import gc
import time
from functools import partial
from typing import Any

from loguru import logger

from jarvis.app.app_parts import AppParts
from jarvis.app.health_beat import HealthBeat
from jarvis.app.reload_preflight import ReloadPreflight
from jarvis.app.reload_state import ReloadState
from jarvis.app.reload_watch import ReloadWatch
from jarvis.config import JarvisConfig
from jarvis.contracts import Heard, Notice, SignalLine
from jarvis.ids import new_id
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.speech.speech_output import SYSTEMS

RELOAD_CODE = 3
RELOADED_EXPIRY_S = 1800.0
RELOADED = "The reload succeeded. Continue where you stopped."


class AppLifecycle:
    """Runs the built parts of one run: the start order, the wait, the reload and the shutdown.

    `start` starts the turn controller, the listening gate and transcription in voice mode, the
    cues, the terminal, the reload watch and the shutdown watch, registers the third startup
    round (Parakeet and the configured TTS engine in voice mode, the memory text embedder, which
    the address classifier shares, and the mind, then the input and the
    microphone in voice mode), runs it, starts the loop watch and the background components, with
    the reflex's phrases rendering one by one into the speech output's clips beside them, and
    resumes a saved reload state, which ends with a notice whose
    `[Context]` line tells System 1 the reload succeeded. That turn carries
    the turn that asked for the reload, within `RELOADED_EXPIRY_S`. Starting the mind registers
    its shutdown steps: the end of the conversation, the brain's sessions and the send gate.
    `wait` returns the exit code once the terminal, the reload watch,
    the shutdown watch or a background component ends. `close` shows the closing state, runs
    every shutdown step with the cancel of the background components and the seed registered
    last, and closes the terminal with its final line.
    """

    def __init__(self, config: JarvisConfig, voice: bool, parts: AppParts):
        self._config = config
        self._voice = voice
        self._parts = parts
        self._failed = self._saved = self._reloading = False
        self._terminal: asyncio.Task[Any] | None = None
        self._reload_watch: asyncio.Task[Any] | None = None
        self._shutdown_watch: asyncio.Task[Any] | None = None

    async def start(self):
        """Starts the run's tasks, runs the third startup round and resumes a saved state.

        After startup the garbage collector collects once and freezes the objects alive then, so
        later collections walk only objects created afterwards.
        """
        config = self._config
        paths = config.paths
        parts = self._parts
        health = HealthBeat(
            parts.bus,
            parts.gateway,
            SYSTEMS[config.tts.engine],
            config.logging.heartbeat_min,
        )
        opened = asyncio.Event()
        parts.tasks.append(asyncio.create_task(parts.controller.run(opened), name="controller"))
        if parts.listening is not None:
            parts.tasks.append(asyncio.create_task(parts.listening.run(), name="listening"))
        if parts.transcription is not None:
            parts.tasks.append(asyncio.create_task(parts.transcription.run(), name="transcription"))
        if parts.cues is not None:
            parts.tasks.append(asyncio.create_task(parts.cues.run(), name="cues"))
        self._terminal = asyncio.create_task(parts.ui.run(), name="terminal")
        reload_check = ReloadPreflight(paths.config_dir.parent)
        self._reload_watch = asyncio.create_task(
            ReloadWatch(
                parts.trigger.wait,
                lambda: parts.controller.view.state == "idle",
                reload_check.check,
                parts.ui.show_system,
                parts.trigger.clear,
            ).run(),
            name="reload",
        )
        self._shutdown_watch = asyncio.create_task(
            parts.shutdown_trigger.run(lambda: parts.controller.view.state == "idle"),
            name="shut_down",
        )
        parts.startup.register("embedder", parts.embedder.load_async, parts.embedder.close)
        if parts.speech_in is not None:
            parts.startup.register("parakeet", parts.speech_in.load, parts.speech_in.stop)
            parts.startup.register(SYSTEMS[config.tts.engine], parts.tts.start, parts.tts.close)
        parts.startup.register("mind", self._start_mind)
        parts.startup.register_open("input", opened.set, parts.controller.barge_in)
        if parts.speech_in is not None:
            parts.startup.register_open(
                "microphone", parts.speech_in.open, partial(parts.speech_in.set_muted, True)
            )
        await parts.startup.run()
        gc.collect()
        gc.freeze()
        logger.info("Garbage collector skips {} startup objects", gc.get_freeze_count())
        parts.loop_watch.start()
        parts.shutdown.register("loop_watch", parts.loop_watch.stop)
        if parts.reflex is not None:
            clips = asyncio.create_task(self._keep_clips(), name="reflex_clips")
            parts.dropping.add(clips)
            clips.add_done_callback(parts.dropping.discard)
        background = {
            "loop_watch": parts.loop_watch.run(),
            "clock": parts.clock.run(),
            "intentions": parts.intentions.run(),
            "health": health.run(),
        }
        if parts.sessions is not None:
            background["sessions"] = parts.sessions.run()
        if parts.gateway.usage is not None:
            background["usage"] = parts.gateway.usage.run(parts.gateway.probe)
        parts.tasks += [asyncio.create_task(run, name=name) for name, run in background.items()]
        await self._resume()
        logger.info("Jarvis started in {} mode", "voice" if self._voice else "text")

    async def wait(self) -> int:
        """Waits until the terminal, the reload watch, the shutdown watch or a background part ends.

        Returns:
            The process exit code: 0 after the user quits or the mind shuts Jarvis down, 1
            after a background component stopped, `RELOAD_CODE` after a reload.
        """
        terminal, reload_watch, shutdown_watch = (
            self._terminal,
            self._reload_watch,
            self._shutdown_watch,
        )
        done, _ = await asyncio.wait(
            [terminal, reload_watch, shutdown_watch, *self._parts.tasks],
            return_when=asyncio.FIRST_COMPLETED,
        )
        self._reloading = reload_watch in done
        stopped = [task for task in done if task not in (terminal, reload_watch, shutdown_watch)]
        for task in stopped:
            logger.opt(exception=task.exception()).error("{} stopped", task.get_name())
        terminal.cancel()
        reload_watch.cancel()
        shutdown_watch.cancel()
        await asyncio.gather(terminal, reload_watch, shutdown_watch, return_exceptions=True)
        self._failed = bool(stopped)
        if self._reloading and not stopped:
            return RELOAD_CODE
        self._reloading = False
        return 1 if stopped else 0

    async def close(self):
        """Runs the shutdown and closes the terminal with the run's final line."""
        parts = self._parts
        try:
            if self._terminal is not None:
                parts.ui.show_closing()
            parts.shutdown.register("background", self._cancel_tasks)
            await parts.shutdown.run()
            logger.info("Jarvis stopped")
        finally:
            if self._terminal is not None:
                line = "Jarvis stopped."
                if self._saved:
                    line = "Jarvis stopped; the conversation is saved."
                if self._failed:
                    logs = self._config.paths.data_dir / "logs" / "jarvis.log"
                    line += f" Errors are logged in {logs}."
                await parts.ui.close(
                    "Reloading..." if self._reloading else line, fade=not self._reloading
                )

    async def _cancel_tasks(self):
        parts = self._parts
        for task in parts.tasks:
            task.cancel()
        cancelled = [*parts.tasks, *parts.dropping]
        await asyncio.gather(*cancelled, return_exceptions=True)
        parts.dropping.clear()

    async def _resume(self):
        parts = self._parts
        resume = parts.resume
        if resume is None:
            return
        await asyncio.sleep(0)
        if resume.conversation_id is not None:
            parts.clock.resume(resume.conversation_id, resume.started_ts, resume.last_ts)
            if resume.off_record:
                parts.memory.turns.begin_off_record(resume.conversation_id)
        if parts.listening is not None and resume.muted:
            parts.listening.restore_muted()
        parts.typed.on = resume.typed
        if resume.conversation_id is not None:
            parts.ui.show_history(await parts.memory.turns.conversation(resume.conversation_id))
        logger.info("Resumed conversation {}", resume.conversation_id)
        now = time.time()
        if resume.requester_turn_id is not None and now - resume.saved_ts <= RELOADED_EXPIRY_S:
            parts.brain.responder.resume_turn(resume.requester_turn_id)
            turn = await parts.memory.turns.get(resume.requester_turn_id)
            if turn is not None and resume.requester_heard is not None:
                parts.runs.seed(turn.utterance_id, resume.requester_heard)
        if resume.by_mind:
            line = SignalLine(tag="Context", label=None, text=RELOADED)
            parts.bus.publish(
                Notice(
                    ts=now,
                    key=new_id("R"),
                    kind="status",
                    text=SignalRenderer().render([line]),
                    expires_ts=now + RELOADED_EXPIRY_S,
                )
            )

    async def _requester_heard(self) -> Heard | None:
        parts = self._parts
        turn_id = parts.trigger.requester_turn_id
        turn = None if turn_id is None else await parts.memory.turns.get(turn_id)
        return None if turn is None else parts.runs.of(turn.utterance_id)

    def _save_reload_state(self, requester_heard: Heard | None):
        parts = self._parts
        parts.reload_store.save(
            ReloadState(
                saved_ts=time.time(),
                conversation_id=parts.clock.conversation_id,
                started_ts=parts.clock.started_ts,
                last_ts=parts.clock.last_ts,
                mind=parts.brain.snapshot(),
                muted=parts.listening is not None and parts.listening.muted,
                typed=parts.typed.on,
                requester_turn_id=parts.trigger.requester_turn_id,
                requester_heard=requester_heard,
                by_mind=parts.trigger.by_mind,
                off_record=parts.clock.conversation_id is not None
                and parts.memory.turns.off_record_in(parts.clock.conversation_id),
            )
        )
        logger.info("Reload state saved for {}", parts.clock.conversation_id)

    async def _end_conversation(self):
        parts = self._parts
        if self._reloading:
            self._save_reload_state(await self._requester_heard())
            return
        try:
            if parts.clock.conversation_id is not None:
                try:
                    await parts.clock.end()
                    self._saved = True
                except Exception:
                    logger.exception("Conversation end failed")
                self._failed = self._failed or not self._saved
        finally:
            parts.brain.responder.delete_transcripts()

    async def _keep_clips(self) -> None:
        """Renders every opener phrase once through the speech output, one at a time."""
        parts = self._parts
        texts = parts.reflex.texts()
        for text in texts:
            try:
                await parts.speech_out.keep(text)
            except Exception:
                logger.exception("Reflex clip failed: {!r}", text)
        logger.debug("Reflex clips rendered: {}", len(texts))

    async def _start_mind(self):
        parts = self._parts
        parts.shutdown.register("conversation", self._end_conversation)
        parts.shutdown.register("mind", self._close_mind)
        return await parts.brain.start()

    async def _close_mind(self):
        try:
            await self._parts.agents.close()
        finally:
            await self._parts.brain.close(self._reloading)
