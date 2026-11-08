import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from functools import partial
from typing import Any, Literal

import numpy as np
from loguru import logger

from jarvis.app.appraisal_queue import AppraisalQueue
from jarvis.audio import SpeechInput
from jarvis.audio.listening import Listening
from jarvis.brain import Brain
from jarvis.bus import EventBus
from jarvis.character import Character
from jarvis.character.turn_signal_detector import TurnSignalDetector
from jarvis.config import JarvisConfig
from jarvis.contracts import SdkRunRecorded
from jarvis.heartbeat import Heartbeat
from jarvis.heartbeat.admission_policy import AdmissionPolicy
from jarvis.heartbeat.quiet_hours import QuietHours
from jarvis.heartbeat.wiki_picker import WikiPicker
from jarvis.heartbeat.wiki_read_tick import WikiReadTick
from jarvis.heartbeat.wiki_topics import WikiTopics
from jarvis.lessons import LessonsConsolidator
from jarvis.lexicon import Lexicon
from jarvis.memory import MemoryStore
from jarvis.memory.embedder import Embedder
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sleep import SleepAgent
from jarvis.sleep.daily_pass import DailyPass
from jarvis.sleep.gist_light_pass import GistLightPass
from jarvis.sleep.gist_long_pass import GistLongPass
from jarvis.sleep.gist_verifier import GistVerifier
from jarvis.sleep.gist_writer import GistWriter
from jarvis.sleep.maintenance_jobs import MaintenanceJobs, _attempt
from jarvis.sleep.maintenance_runner import MaintenanceRunner
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.speech import SpeechOutput
from jarvis.speech.text_speech_output import TextSpeechOutput
from jarvis.turns import TurnController
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.feature_extractor import FeatureExtractor
from jarvis.turns.pause_audio_store import PauseAudioStore
from jarvis.turns.prosody_meter import ProsodyMeter
from jarvis.turns.smart_turn_model import MODEL_FILE, SmartTurnModel
from jarvis.turns.token_classifier import TokenClassifier
from jarvis.turns.turn_calibration import TurnCalibration
from jarvis.turns.turn_calibrator import TurnCalibrator
from jarvis.ui import TerminalUI
from jarvis.ui.ui_sources import UiSources
from jarvis.vision import VisionService
from jarvis.vision.model_files import VisionModelFiles
from jarvis.wiki import WikiReader
from jarvis.workers import WorkerPool
from jarvis.workers.escalation_runner import EscalationRunner
from jarvis.workers.task_worker import TaskWorker

WORKER_GRACE_S = 5.0
MAINTENANCE_TIMEOUT_S = 120.0


class JarvisApp:
    """Builds and wires every component, runs the terminal UI and shuts everything down.

    Startup renders the terminal the moment the database, the lexicon and the components that
    feed the first frame are ready: the lazy embedder, the brain, the character, Smart Turn and
    the controller, whose subscription and run loop start before the frame, then the microphone
    opens. The embedder load, the speech output load, the vision files and start and the brain's
    sessions run behind that first frame in one gather, every load running to its end before the
    first failure propagates.
    Voice mode keeps one `Listening` gate. It closes at the idle deadline, at the M key or at the
    `mute` tool, and the microphone keeps running for the owner's name; a name hit opens the gate
    and the sentence carrying it becomes the first turn.
    Text mode runs the same brain with replies written to the terminal by `TextSpeechOutput`,
    without speech input or camera, and the narrator counts written text as instant. `vision=True`
    adds the camera in voice mode
    when `vision.enabled` holds too; the command line leaves it out in the current stage.
    `heartbeat=False` leaves the heartbeat out.

    `MaintenanceRunner` schedules every maintenance pass. The end tier runs the sleep ingest and
    the lessons capture over the conversations awaiting each, then the character appraisal over
    the conversations of this run whose ingest and capture both finished. The long and daily tiers
    run that same end drain first, so a conversation whose pass failed is retried at the next
    tick. The weekly character pass waits for the background seed.

    The gateway's usage gate is loaded from `kv` before any component opens a session. A
    background task probes Claude at the gate's schedule, and the maintenance runner holds every
    tier while usage is spent.

    The run ends on Ctrl-D or Ctrl-C, or when a background component stops. Shutdown mutes the
    microphone, stops speech in progress, which interrupts the responder, cancels
    the background components and the seed, gives running workers `WORKER_GRACE_S` to finish and
    cancels the rest, closes the brain's sessions, ends an open conversation and drains the end
    tier for up to `MAINTENANCE_TIMEOUT_S`, then stops the camera, speech input and speech output
    and closes the database. The terminal shows its closing state throughout and then closes
    with one final line: that Jarvis stopped, whether the conversation is saved, and the log
    path when a step failed; it closes even when the shutdown raises or is cancelled. Every
    shutdown step runs: a step that raises is logged and shutdown continues with the next. A
    failure during startup runs the shutdown steps of every component whose start began, then
    propagates.
    """

    def __init__(
        self,
        config: JarvisConfig,
        mode: Literal["voice", "text"],
        heartbeat: bool,
        *,
        vision: bool = False,
    ):
        voice = mode == "voice"
        self._config = config.model_copy(
            update={
                "vision": config.vision.model_copy(
                    update={"enabled": voice and vision and config.vision.enabled}
                ),
                "heartbeat": config.heartbeat.model_copy(
                    update={"enabled": heartbeat and config.heartbeat.enabled}
                ),
            }
        )
        self._voice = voice
        self._spent = 0.0

    async def run(self) -> int:
        """Runs Jarvis until the user quits.

        Returns:
            The process exit code: 0 after the user quits, 1 after a background component
            stopped.
        """
        config = self._config
        paths = config.paths
        run_dir = paths.data_dir / "run"
        prompts = PromptLibrary(paths.config_dir / "prompts", run_dir, config.owner.name)
        bus = EventBus(asyncio.get_running_loop())
        embedder = Embedder(config.memory.embed_model, paths.models_dir)
        memory = MemoryStore(config, bus, embedder)
        started: set[str] = set()
        failed = saved = False
        tasks: list[asyncio.Task[Any]] = []
        dropping: set[asyncio.Task[Any]] = set()
        seeding: asyncio.Task[Any] | None = None
        try:
            await memory.open()
            orphans = await memory.conversations.close_orphans(time.time())
            if orphans:
                logger.info("Closed orphaned conversations {}", orphans)
            gateway = ClaudeGateway(
                config.claude,
                config.budget,
                memory.runs,
                bus,
                config.usage,
                memory.kv,
                config.owner.name,
                prompts.file("sentence_check"),
                run_dir / "probe",
            )
            if gateway.usage is not None:
                await gateway.usage.load()
            reader = WikiReader(paths.wiki_dir, paths.wiki_sections)
            lexicon = Lexicon(memory, reader, gateway, prompts, config)
            await lexicon.start()
            pool = WorkerPool(
                TaskWorker(
                    gateway,
                    lambda request: brain.context.for_task(request),
                    config.workers,
                    paths.wiki_dir,
                ),
                EscalationRunner(
                    gateway,
                    prompts.file("escalation"),
                    run_dir / "escalation",
                    config.workers.escalation_budget_usd,
                ),
                memory.tasks,
                gateway,
                bus,
                config.workers,
            )
            vision = (
                VisionService(config.vision, paths.models_dir, bus)
                if config.vision.enabled
                else None
            )
            listening = None
            if self._voice:

                def drop_listening_utterance() -> None:
                    task = asyncio.get_running_loop().create_task(controller.drop_utterance())
                    dropping.add(task)
                    task.add_done_callback(dropping.discard)

                listening = Listening(
                    config.listen,
                    bus,
                    lambda: speech_out.is_playing(),
                    lambda muted: speech_in.set_user_muted(muted),
                    drop_listening_utterance,
                )
            brain = Brain(
                config,
                gateway,
                memory,
                pool,
                vision,
                _frames(vision),
                bus,
                (lambda: speech_out.is_playing()) if self._voice else (lambda: False),
                lexicon=lexicon,
                listening=listening,
            )
            character = Character(
                memory,
                memory.turns,
                memory.memories,
                gateway,
                prompts,
                brain.personality.core,
                pool.escalate,
                config,
                time.time,
            )

            async def mute(muted: bool):
                if listening is not None:
                    listening.set_owner_muted(muted)

            ui = TerminalUI(
                bus,
                config.ui,
                UiSources(
                    turn=lambda: controller.view,
                    human=lambda: vision.latest_state() if vision is not None else None,
                    running=pool.running,
                    spent_today=lambda: self._spent,
                    clause=lambda: speech_out.current_clause_text(),
                    connection_trouble=lambda: brain.voice.connection_trouble,
                ),
                paths.data_dir / "logs" / "native.log",
                mute if self._voice else None,
            )
            speech_out = (
                SpeechOutput(config.tts)
                if self._voice
                else TextSpeechOutput(ui.write, config.tts)
            )
            speech_in = (
                SpeechInput(
                    config.audio,
                    config.listen,
                    paths.models_dir,
                    bus,
                    lexicon.matcher,
                    speech_out.is_playing,
                    lambda: listening.muted,
                )
                if self._voice
                else None
            )
            smart_turn = None
            if self._voice:
                smart_turn = await asyncio.to_thread(
                    SmartTurnModel,
                    paths.models_dir / MODEL_FILE,
                    config.turns.smart_turn_threads,
                )
            clock = ConversationClock(config.turns, bus, memory.conversations, memory.turns)
            quiet = QuietHours(config.heartbeat.quiet_start, config.heartbeat.quiet_end)
            calibration = paths.data_dir / "turn_calibration.json"
            controller = TurnController(
                config.turns,
                config.words,
                config.audio,
                config.heartbeat,
                bus,
                speech_in,
                speech_out,
                vision,
                brain.responder,
                memory.turns,
                memory.pauses,
                memory.proposals,
                clock,
                smart_turn,
                FeatureExtractor(TokenClassifier(config.words.hold_words), ProsodyMeter()),
                EndOfTurnPolicy(config.turns.eot, TurnCalibration.load(calibration)),
                PauseAudioStore(paths.data_dir / "pause_audio", config.turns.eot.pause_audio_cap),
                lambda now: quiet.contains(datetime.fromtimestamp(now)),
            )
            sleep = SleepAgent(gateway, memory, bus, config, pool.escalate)
            lessons = LessonsConsolidator(gateway, memory, bus, config)
            checker = SentenceCheck(gateway, prompts, config.sleep.check_budget_usd)
            writer = GistWriter(gateway, prompts, config.sleep.gist_budget_usd)
            verifier = GistVerifier(checker, writer)
            gist_long = GistLongPass(memory, reader, writer, verifier, gateway, config.memory)
            appraisals = AppraisalQueue(memory.conversations)
            end = [
                (appraisals.watch(memory.conversations.pending_ingest), sleep.ingest),
                (appraisals.watch(memory.conversations.pending_capture), lessons.capture),
                (appraisals.pending, character.appraise),
            ]
            seeding = asyncio.create_task(_attempt("Character seed", character.seed()))
            jobs = MaintenanceJobs(
                end=end,
                light=[
                    GistLightPass(memory, reader, writer, verifier, gateway, config.memory).run,
                    lexicon.curate,
                ],
                long=[],
                daily=[],
                weekly=[partial(_after, seeding, character.weekly)],
            )
            jobs.long.extend([jobs.drain_end, gist_long.run])
            jobs.daily.extend(
                [
                    jobs.drain_end,
                    DailyPass(gateway, memory, prompts, gist_long, config).run,
                    TurnCalibrator(memory.pauses, config.turns.eot, calibration).run,
                    lexicon.harvest,
                    character.duel,
                    character.accumulate,
                    character.export,
                ]
            )
            runner = MaintenanceRunner(
                config.sleep,
                bus,
                memory.kv,
                jobs,
                time.time,
                config.character.weekly_at,
                lambda: gateway.available,
            )
            tasks.append(asyncio.create_task(controller.run(), name="controller"))
            if listening is not None:
                tasks.append(asyncio.create_task(listening.run(), name="listening"))
            if speech_in is not None:
                started.add("speech input")
                await speech_in.start()
            started.add("terminal")
            terminal = asyncio.create_task(ui.run(), name="terminal")
            loads: list[Awaitable[Any]] = [asyncio.to_thread(embedder.load)]
            if self._voice:
                started.add("speech output")
                loads.append(speech_out.start())
            if vision is not None:
                started.add("vision")

                async def start_vision():
                    await asyncio.to_thread(VisionModelFiles(paths.models_dir).ensure)
                    await vision.start()

                loads.append(start_vision())
            started.add("brain")
            loads.append(brain.start())
            results = await asyncio.gather(*loads, return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    raise result
            background = {
                "memory": memory.run(),
                "clock": clock.run(),
                "maintenance": runner.run(),
                "signals": TurnSignalDetector(
                    bus, memory.turns, memory.personality, embedder, config.character
                ).run(),
                "spend": self._follow_spend(bus, gateway),
            }
            if gateway.usage is not None:
                background["usage"] = gateway.usage.run(gateway.probe)
            if config.heartbeat.enabled:
                topics = WikiTopics(
                    paths.wiki_dir,
                    paths.wiki_sections,
                    embedder,
                    config.character.accumulation["cluster_cosine"],
                )
                background["heartbeat"] = Heartbeat(
                    AdmissionPolicy(config.heartbeat),
                    WikiPicker(
                        reader,
                        memory.heartbeats,
                        memory.kv,
                        memory.memories,
                        config.heartbeat.reread_after_h,
                        character.interest_page,
                        config.character.interest["pick_share_by_lp"],
                        int(time.time()),
                    ),
                    WikiReadTick(
                        gateway,
                        config.heartbeat,
                        reader,
                        prompts,
                        character.concerns,
                        paths.wiki_dir,
                        topics,
                    ),
                    memory.heartbeats,
                    controller,
                    vision,
                    gateway,
                    memory.turns,
                    memory.personality,
                    bus,
                    config.heartbeat,
                    config.character.appraisal["source_weight"]["heartbeat_read"],
                ).run()
            tasks += [asyncio.create_task(run, name=name) for name, run in background.items()]
            logger.info("Jarvis started in {} mode", "voice" if self._voice else "text")
            done, _ = await asyncio.wait([terminal, *tasks], return_when=asyncio.FIRST_COMPLETED)
            stopped = [task for task in done if task is not terminal]
            for task in stopped:
                logger.opt(exception=task.exception()).error("{} stopped", task.get_name())
            terminal.cancel()
            await asyncio.gather(terminal, return_exceptions=True)
            failed = bool(stopped)
            return 1 if stopped else 0
        finally:
            try:
                if "terminal" in started:
                    ui.show_closing()
                if "speech input" in started:
                    speech_in.set_muted(True)
                if "brain" in started:
                    await _attempt("Barge-in", controller.barge_in("key"))
                if seeding is not None:
                    seeding.cancel()
                for task in tasks:
                    task.cancel()
                cancelled = [t for t in (seeding, *tasks, *dropping) if t is not None]
                await asyncio.gather(*cancelled, return_exceptions=True)
                dropping.clear()
                if "brain" in started:
                    deadline = time.monotonic() + WORKER_GRACE_S
                    while pool.running() and time.monotonic() < deadline:
                        await asyncio.sleep(0.1)
                    await _attempt("Worker pool close", pool.close())
                    await _attempt("Brain close", brain.close())
                    if clock.conversation_id is not None:
                        ended = await _attempt("Conversation end", clock.end())
                        try:
                            await asyncio.wait_for(runner.drain_end(), MAINTENANCE_TIMEOUT_S)
                            saved = ended
                        except TimeoutError:
                            logger.warning(
                                "Maintenance passes ran past {} s", MAINTENANCE_TIMEOUT_S
                            )
                        except Exception:
                            logger.exception("Maintenance passes failed")
                        failed = failed or not saved
                if "vision" in started:
                    await _attempt("Vision stop", vision.stop())
                if "speech input" in started:
                    await _attempt("Speech input stop", speech_in.stop())
                if "speech output" in started:
                    await _attempt("Speech output close", speech_out.close())
                await _attempt("Database close", memory.close())
                logger.info("Jarvis stopped")
            finally:
                if "terminal" in started:
                    line = "Jarvis stopped."
                    if saved:
                        line = "Jarvis stopped; the conversation is saved."
                    if failed:
                        line += f" Errors are logged in {paths.data_dir / 'logs' / 'jarvis.log'}."
                    await ui.close(line)

    async def _follow_spend(self, bus: EventBus, gateway: ClaudeGateway):
        subscription = bus.subscribe(SdkRunRecorded)
        self._spent = await gateway.spent_today()
        async for _ in subscription:
            self._spent = await gateway.spent_today()


async def _after(first: asyncio.Task[Any], job: Callable[[], Awaitable[Any]]):
    await asyncio.wait([first])
    await job()


def _frames(
    vision: VisionService | None,
) -> Callable[[int], list[tuple[float, np.ndarray]]] | None:
    if vision is None:
        return None
    return lambda n: [(frame.ts, frame.rgb) for frame in vision.recent_frames(n)]
