import asyncio
import time
from functools import partial
from typing import Any

from loguru import logger

from jarvis.app.app_parts import AppParts
from jarvis.app.maintenance_builder import MaintenanceBuilder
from jarvis.app.reload_preflight import ReloadPreflight
from jarvis.app.reload_state import ReloadState
from jarvis.app.reload_watch import ReloadWatch
from jarvis.character.turn_signal_detector import TurnSignalDetector
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    ConversationEnded,
    HandoverState,
    Heard,
    Injection,
    SignalLine,
    SpeakerLabelled,
    SpeechProposal,
    TaskRequest,
)
from jarvis.ids import new_id
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.skills.skill_migration import SkillMigration
from jarvis.sleep.maintenance_jobs import attempt
from jarvis.speech.speech_output import SYSTEMS
from jarvis.vision.model_files import VisionModelFiles
from jarvis.workers.worker_supervisor import WorkerSupervisor

WORKER_GRACE_S = 5.0
MAINTENANCE_TIMEOUT_S = 120.0
RELOAD_CODE = 3
RELOADED_EXPIRY_S = 1800.0
RELOADED = "The reload succeeded. Continue where you stopped."
SLEEPING = "Sleeping before shutdown, at most {cap:.0f} s. Ctrl+C exits now."


class AppLifecycle:
    """Runs the built parts of one run: the start order, the wait, the reload and the shutdown.

    `start` starts the turn controller, the people, the roster follower, the listening gate in
    voice mode, the terminal, the reload watch and the shutdown watch, registers the third
    startup round (Parakeet and the configured TTS engine in voice mode, the memory text
    embedder, the camera when vision runs, the reflection and the mind, then the input, the
    microphone in voice mode and the heartbeat when it runs), refreshes the learned and
    owner's skills so the first session prompt holds both menus, runs it, starts the loop watch
    and the background components, and resumes a saved reload state, which ends with a status
    proposal whose `[Context]` line tells System 1 the reload succeeded. The status turn carries the
    turn that asked for the reload, within `RELOADED_EXPIRY_S`. Starting the mind registers
    its shutdown steps: the end of the conversation with its maintenance drain, the brain's
    sessions and the workers. `wait` returns the exit code once the terminal, the reload watch,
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
        self._pending_tasks: list[TaskRequest] = []
        self._task_cores: dict[str, int] = {}
        self._companions: dict[str, HandoverState] = {}

    async def start(self):
        """Starts the run's tasks, runs the third startup round and resumes a saved state."""
        config = self._config
        paths = config.paths
        parts = self._parts
        opened = asyncio.Event()
        parts.tasks.append(asyncio.create_task(parts.controller.run(opened), name="controller"))
        parts.tasks.append(asyncio.create_task(parts.people.run(), name="people"))
        parts.tasks.append(asyncio.create_task(self._follow_roster(), name="roster"))
        if parts.listening is not None:
            parts.tasks.append(asyncio.create_task(parts.listening.run(), name="listening"))
        if parts.wake_cue is not None:
            parts.tasks.append(asyncio.create_task(parts.wake_cue.run(), name="wake_cue"))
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
            parts.shutdown_trigger.run(
                lambda: parts.controller.view.state == "idle"
            ),
            name="shut_down",
        )
        if parts.speech_in is not None:
            parts.startup.register("parakeet", parts.speech_in.load, parts.speech_in.stop)
            parts.startup.register(SYSTEMS[config.tts.engine], parts.tts.start, parts.tts.close)
        parts.startup.register("embedder", partial(asyncio.to_thread, parts.embedder.load))
        if parts.vision is not None:
            parts.startup.register("vision", self._start_vision, parts.vision.stop)
        parts.startup.register("reflection", parts.reflector.start, parts.reflector.close)
        parts.startup.register("mind", self._start_mind)
        parts.startup.register_open(
            "input", opened.set, partial(parts.controller.barge_in, "key")
        )
        if parts.speech_in is not None:
            parts.startup.register_open(
                "microphone", parts.speech_in.open, partial(parts.speech_in.set_muted, True)
            )
        if config.heartbeat.enabled:
            parts.heartbeat = MaintenanceBuilder(config).heartbeat(parts)
            parts.startup.register_open("heartbeat", self._start_heartbeat)
        await parts.skills.refresh()
        migration = SkillMigration(
            config.paths.data_dir / "worker_types",
            parts.learned_skills.store,
            parts.skills.owner_names(),
        )
        await asyncio.to_thread(migration.run)
        await parts.skills.refresh()
        await parts.startup.run()
        if parts.resume is None:
            await parts.places.survey_if_empty(parts.pool.submit)
        parts.loop_watch.start()
        parts.shutdown.register("loop_watch", parts.loop_watch.stop)
        background = {
            "memory": parts.memory.run(),
            "loop_watch": parts.loop_watch.run(),
            "clock": parts.clock.run(),
            "maintenance": parts.runner.run(),
            "signals": TurnSignalDetector(
                parts.bus, parts.memory.turns, parts.memory.personality
            ).run(),
            "workers_idle": parts.pool.run_idle_close(),
            "approvals": parts.gate.run(),
            "places": parts.places.follow(),
            "wikis": parts.wikis.run(),
            "intentions": parts.intentions.run(),
            "off_record": parts.off_record.follow(),
            "night": parts.night.run(),
            "skills": parts.skills.run(),
            "workers_watch": WorkerSupervisor(
                parts.worker, parts.bus, config.workers.quiet_s
            ).run(),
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
        stopped = [
            task for task in done if task not in (terminal, reload_watch, shutdown_watch)
        ]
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
        if parts.seeding is not None:
            parts.seeding.cancel()
        for task in parts.tasks:
            task.cancel()
        cancelled = [t for t in (parts.seeding, *parts.tasks, *parts.dropping) if t is not None]
        await asyncio.gather(*cancelled, return_exceptions=True)
        parts.dropping.clear()

    async def _follow_roster(self):
        parts = self._parts
        subscription = parts.bus.subscribe(SpeakerLabelled, ConversationEnded)
        present: list[str] = []
        try:
            async for event in subscription:
                roster = [] if isinstance(event, ConversationEnded) else parts.people.roster
                ids = [person.person_id for person in roster]
                if ids != present:
                    present = ids
                    await parts.lexicon.set_present(roster)
        finally:
            subscription.close()

    async def _start_vision(self):
        await asyncio.to_thread(VisionModelFiles(self._config.paths.models_dir).ensure)
        await self._parts.vision.start()

    async def _resume(self):
        parts = self._parts
        resume = parts.resume
        if resume is None:
            return
        await asyncio.sleep(0)
        if resume.conversation_id is not None:
            parts.clock.resume(resume.conversation_id, resume.started_ts, resume.last_ts)
        if parts.listening is not None and resume.muted:
            parts.listening.set_owner_muted(True)
        parts.typed.on = resume.typed
        self._restore_companions(resume)
        for request in resume.tasks:
            await parts.pool.submit(request)
        await self._adopt_companions(resume)
        if resume.conversation_id is not None:
            parts.ui.show_history(await parts.memory.turns.conversation(resume.conversation_id))
        logger.info(
            "Resumed conversation {} with {} tasks and {} companions",
            resume.conversation_id,
            len(resume.tasks),
            len(resume.companions),
        )
        now = time.time()
        if resume.requester_turn_id is not None and now - resume.saved_ts <= RELOADED_EXPIRY_S:
            parts.brain.responder.resume_turn(resume.requester_turn_id)
            turn = await parts.memory.turns.get(resume.requester_turn_id)
            if turn is not None and resume.requester_heard is not None:
                parts.runs.seed(turn.utterance_id, resume.requester_heard)
        if resume.by_mind:
            await parts.controller.propose_speech(self._reloaded(now))

    def _reloaded(self, now: float) -> SpeechProposal:
        line = SignalRenderer().render([SignalLine(tag="Context", label=None, text=RELOADED)])
        ref = new_id("R")
        return SpeechProposal(
            proposal_id=new_id("Q"),
            source="status",
            source_ref=ref,
            priority=2,
            injection=Injection(kind="status", lines=[line], source_ref=ref),
            evidence_ids=[],
            created_ts=now,
            expires_ts=now + RELOADED_EXPIRY_S,
        )

    def _restore_companions(self, resume: ReloadState):
        parts = self._parts
        for task_id, state in resume.companions.items():
            parts.worker.restore(task_id, state)

    async def _adopt_companions(self, resume: ReloadState):
        parts = self._parts
        carried = {request.task_id for request in resume.tasks}
        for task_id in resume.companions:
            if task_id not in carried:
                await parts.pool.adopt(task_id)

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
                reflection=parts.reflector.snapshot(),
                muted=parts.listening is not None and parts.listening.muted,
                people=parts.people.snapshot(),
                tasks=self._pending_tasks,
                cores=self._task_cores,
                companions=self._companions,
                typed=parts.typed.on,
                requester_turn_id=parts.trigger.requester_turn_id,
                requester_heard=requester_heard,
                by_mind=parts.trigger.by_mind,
            )
        )
        logger.info("Reload state saved for {}", parts.clock.conversation_id)

    async def _end_conversation(self):
        parts = self._parts
        if self._reloading:
            self._save_reload_state(await self._requester_heard())
            return
        if parts.clock.conversation_id is not None:
            ended = await attempt("Conversation end", parts.clock.end())
            try:
                await asyncio.wait_for(parts.runner.drain_end(), MAINTENANCE_TIMEOUT_S)
                self._saved = ended
            except TimeoutError:
                logger.warning("Maintenance passes ran past {} s", MAINTENANCE_TIMEOUT_S)
            except Exception:
                logger.exception("Maintenance passes failed")
            self._failed = self._failed or not self._saved
        await self._sleep_at_shutdown()

    async def _sleep_at_shutdown(self):
        """Runs the rare tiers due before their next slot; the owner's Ctrl+C cancels them."""
        parts = self._parts

        def announce(cap: float):
            line = SLEEPING.format(cap=cap)
            logger.info(line)
            if self._terminal is not None:
                parts.ui.show_system(line)

        sleeping = asyncio.create_task(parts.runner.at_shutdown(announce))
        waits: set[asyncio.Task[Any]] = {sleeping}
        quit_key = None
        if self._terminal is not None:
            quit_key = asyncio.create_task(parts.ui.wait_quit())
            waits.add(quit_key)
        await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        if not sleeping.done():
            sleeping.cancel()
            logger.info("Sleep at shutdown ended by the owner's Ctrl+C")
        if quit_key is not None:
            quit_key.cancel()
        for outcome in await asyncio.gather(*waits, return_exceptions=True):
            if isinstance(outcome, Exception):
                logger.opt(exception=outcome).error("Sleep at shutdown failed")

    async def _close_workers(self):
        pool = self._parts.pool
        if self._reloading:
            running = {record.task_id for record in pool.running()}
            companions = pool.companions()
            living = running | {record.task_id for record in companions}
            self._pending_tasks.extend(
                TaskRequest.model_validate(
                    record.model_dump(include=set(TaskRequest.model_fields))
                )
                for record in pool.running()
            )
            self._companions = {
                record.task_id: self._parts.worker.snapshot(record.task_id)
                for record in companions
            }
            self._task_cores = {
                task_id: number
                for task_id, number in self._parts.cores.snapshot().items()
                if task_id in living
            }
        else:
            deadline = time.monotonic() + WORKER_GRACE_S
            while pool.running() and time.monotonic() < deadline:
                await asyncio.sleep(0.1)
        await pool.close(end=not self._reloading)

    async def _start_mind(self):
        parts = self._parts
        parts.shutdown.register("maintenance", self._end_conversation)
        parts.shutdown.register("mind", parts.brain.close)
        parts.shutdown.register("workers", self._close_workers)
        parts.shutdown.register("workers", parts.gate.close)
        return await parts.brain.start()

    def _start_heartbeat(self):
        self._parts.tasks.append(
            asyncio.create_task(self._parts.heartbeat.run(), name="heartbeat")
        )
