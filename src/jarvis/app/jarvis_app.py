import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from functools import partial
from typing import Any, Literal

import numpy as np
import sounddevice
from loguru import logger

from jarvis.app.appraisal_queue import AppraisalQueue
from jarvis.app.loop_watch import LoopWatch
from jarvis.app.reload_preflight import ReloadPreflight
from jarvis.app.reload_state import ReloadState
from jarvis.app.reload_store import ReloadStore
from jarvis.app.reload_trigger import ReloadTrigger
from jarvis.app.reload_watch import ReloadWatch
from jarvis.app.self_tools import SelfTools
from jarvis.app.shutdown import Shutdown
from jarvis.app.startup import Startup
from jarvis.app.step_in import StepInRunner
from jarvis.audio import SpeechInput
from jarvis.audio.listening import Listening
from jarvis.brain import Brain
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.day_lines import DayLines
from jarvis.brain.memory_tools import MemoryTools
from jarvis.brain.provenance import Provenance
from jarvis.bus import EventBus
from jarvis.character import Character
from jarvis.character.turn_signal_detector import TurnSignalDetector
from jarvis.config import JarvisConfig
from jarvis.contracts import ConversationEnded, SpeakerLabelled, TaskRequest, TypedMode
from jarvis.cores import CoreNames
from jarvis.findings import FindingShelf
from jarvis.findings.finding_store import FindingStore
from jarvis.heartbeat import Heartbeat
from jarvis.heartbeat.admission_policy import AdmissionPolicy
from jarvis.heartbeat.quiet_hours import QuietHours
from jarvis.heartbeat.wiki_picker import WikiPicker
from jarvis.heartbeat.wiki_read_tick import WikiReadTick
from jarvis.heartbeat.wiki_topics import WikiTopics
from jarvis.intentions import Intentions
from jarvis.lessons import LessonsConsolidator
from jarvis.lexicon import Lexicon
from jarvis.memory import MemoryStore
from jarvis.memory.embedder import Embedder
from jarvis.memory.speaker_correction_store import SpeakerCorrectionStore
from jarvis.night import Night
from jarvis.people import People
from jarvis.people.owner_name import OwnerName
from jarvis.people.speaker_embedder import MODEL_FILE as SPEAKER_MODEL_FILE
from jarvis.people.speaker_embedder import SpeakerEmbedder
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.time_sense import TimeSense
from jarvis.places import PlaceBook
from jarvis.places.place_store import PlaceStore
from jarvis.reflection import Reflector
from jarvis.reflection.calibration import Calibration
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.sleep import SleepAgent
from jarvis.sleep.core_pass import CorePass
from jarvis.sleep.daily_pass import DailyPass
from jarvis.sleep.gist_light_pass import GistLightPass
from jarvis.sleep.gist_long_pass import GistLongPass
from jarvis.sleep.gist_verifier import GistVerifier
from jarvis.sleep.gist_writer import GistWriter
from jarvis.sleep.identity_pass import IdentityPass
from jarvis.sleep.maintenance_jobs import MaintenanceJobs, _attempt
from jarvis.sleep.maintenance_runner import MaintenanceRunner
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.sleep.use_pass import UsePass
from jarvis.speech import SpeechOutput
from jarvis.speech.speech_router import SpeechRouter
from jarvis.speech.text_speech_output import TextSpeechOutput
from jarvis.turns import TurnController
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.feature_extractor import FeatureExtractor
from jarvis.turns.off_record import OffRecord
from jarvis.turns.pause_audio_store import PauseAudioStore
from jarvis.turns.prosody_meter import ProsodyMeter
from jarvis.turns.smart_turn_model import MODEL_FILE, SmartTurnModel
from jarvis.turns.speaker_runs import SpeakerRuns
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
from jarvis.workers.worker_supervisor import WorkerSupervisor

WORKER_GRACE_S = 5.0
MAINTENANCE_TIMEOUT_S = 120.0
RELOAD_CODE = 3


class JarvisApp:
    """Builds and wires every component, runs the terminal UI and shuts everything down.

    `Startup` loads the systems and reports each one, in three rounds whose systems load together.
    The database and the CAM++ speaker embedder, on a worker thread, load first; with the model
    file absent the embedder reports `failed` with that detail and `People` labels every segment
    as the owner with band `assumed`. The database step loads the `OwnerName` from the owner's
    person row and ranks the core memories with `CorePass`; the gateway, its usage gate and every
    component that renders a prompt are built after it. The lexicon, the stored voice profiles of
    `People` and, in voice mode, the VAD model and Smart Turn load next, since the turn
    controller is built from them; the controller's subscription and the speaker labelling of
    `People` then open and the terminal renders. One `SpeakerRuns` reads the speakers of each
    turn for the turn controller and the mind, and every roster change reloads the lexicon's
    matcher with the aliases of the people present. Then Parakeet and Pocket TTS in voice mode,
    the memory text embedder, the camera when vision runs, the mind's session and the
    reflection's listening on the bus load together; the `Reflector` closes after the end of the
    conversation, so its queue expires the conversation's thoughts. Once the mind has reported,
    the turn controller starts handling the bus, a typed line sent during loading included, the
    microphone opens in voice mode, and the heartbeat starts.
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
    tick. The daily tier also runs the guest retention of `People`, the `IdentityPass` over the
    speaker corrections, and, last, `CorePass`. The weekly character pass
    waits for the background seed.

    The gateway's usage gate is loaded from `kv` with the database, before any component opens a
    session. A background task probes Claude at the gate's schedule, and the maintenance runner
    holds every tier while usage is spent.

    Ctrl-R reloads Jarvis. `ReloadWatch` waits for the turn controller to be idle, then
    `ReloadPreflight` checks that the code on disk imports; a failure shows its error as a
    system line and the run goes on. A passing check ends the run with `RELOAD_CODE`: shutdown
    saves a `ReloadState` to `<data_dir>/run/reload.json` in place of ending the conversation
    and its maintenance passes, the requests of every queued and running task included, which
    are saved without the worker grace wait. The next start takes the file once, and a file that
    fails to read starts Jarvis as usual: the orphan close keeps its conversation,
    `ConversationClock` resumes it, the mind, the reflection with its queued thoughts, the
    people, the mute state, the typed-mode flag and the core numbers return, the saved tasks are
    submitted again and the transcript refills from the conversation's stored turns.

    The run ends on Ctrl-D or Ctrl-C, or when a background component stops. `Shutdown` runs the
    close step of every system whose load began, the last started first, after cancelling the
    background components and the seed: it stops speech in progress, which interrupts the
    responder, mutes the microphone, gives running workers `WORKER_GRACE_S` to finish and cancels
    the rest, closes the brain's sessions, ends an open conversation and drains the end tier for
    up to `MAINTENANCE_TIMEOUT_S`, then stops the camera, speech output and speech input and
    closes the database. The terminal shows its closing state throughout and then closes with one
    final line: that Jarvis stopped, whether the conversation is saved, and the log path when a
    step failed; it closes even when the shutdown raises or is cancelled. A failure during startup
    runs the same shutdown, then propagates.
    """

    def __init__(
        self,
        config: JarvisConfig,
        mode: Literal["voice", "text"],
        heartbeat: bool,
        *,
        vision: bool = False,
        input_stream: Callable[..., Any] = sounddevice.InputStream,
        output_stream: Callable[..., Any] = sounddevice.OutputStream,
    ):
        self._input_stream = input_stream
        self._output_stream = output_stream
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

    async def run(self) -> int:
        """Runs Jarvis until the user quits.

        Returns:
            The process exit code: 0 after the user quits, 1 after a background component
            stopped, `RELOAD_CODE` after a reload.
        """
        config = self._config
        paths = config.paths
        run_dir = paths.data_dir / "run"
        loop_watch = LoopWatch(config.turns.loop_stall_s, paths.data_dir / "logs" / "stalls.log")
        bus = EventBus(asyncio.get_running_loop())
        embedder = Embedder(config.memory.embed_model, paths.models_dir)
        memory = MemoryStore(config, bus, embedder)
        owner = OwnerName(memory.persons)
        time_sense = TimeSense(
            memory.turns, memory.conversations, memory.heartbeats, config.time.timezone, owner
        )
        off_record = OffRecord(bus)
        prompts = PromptLibrary(paths.config_dir / "prompts", run_dir, owner)
        shutdown = Shutdown(bus)
        startup = Startup(bus, shutdown)
        startup.declare(
            "database",
            "speaker_embedder",
            "lexicon",
            "people",
            *(("vad", "smart_turn", "parakeet", "pocket_tts") if self._voice else ()),
            "embedder",
            *(("vision",) if config.vision.enabled else ()),
            "mind",
            "reflection",
            "input",
            *(("microphone",) if self._voice else ()),
            *(("heartbeat",) if config.heartbeat.enabled else ()),
        )
        reload_store = ReloadStore(run_dir / "reload.json")
        resume = reload_store.take(time.time(), config.turns.conversation_idle_s)
        failed = saved = reloading = False
        tasks: list[asyncio.Task[Any]] = []
        dropping: set[asyncio.Task[Any]] = set()
        seeding: asyncio.Task[Any] | None = None
        terminal: asyncio.Task[Any] | None = None
        reload_watch: asyncio.Task[Any] | None = None
        pending_tasks: list[TaskRequest] = []
        task_cores: dict[str, int] = {}

        async def cancel_tasks():
            if seeding is not None:
                seeding.cancel()
            for task in tasks:
                task.cancel()
            cancelled = [t for t in (seeding, *tasks, *dropping) if t is not None]
            await asyncio.gather(*cancelled, return_exceptions=True)
            dropping.clear()

        try:
            async def open_database():
                await memory.open()
                await owner.load()
                await CorePass(memory.memories, config.memory).run()
                orphans = await memory.conversations.close_orphans(
                    time.time(), None if resume is None else resume.conversation_id
                )
                if orphans:
                    logger.info("Closed orphaned conversations {}", orphans)

            speaker_model = paths.models_dir / SPEAKER_MODEL_FILE
            speaker_embedder: SpeakerEmbedder | None = None

            async def load_speaker_embedder():
                nonlocal speaker_embedder
                if not speaker_model.exists():
                    logger.warning("Speaker model {} absent", speaker_model)
                    return "failed", "model file absent; every speaker is the owner, assumed"
                speaker_embedder = await asyncio.to_thread(SpeakerEmbedder, speaker_model)

            startup.register("database", open_database, memory.close)
            startup.register("speaker_embedder", load_speaker_embedder)
            await startup.run()
            gateway = ClaudeGateway(
                config.claude,
                config.budget,
                memory.runs,
                bus,
                config.usage,
                memory.kv,
                owner,
                prompts.file("sentence_check"),
                run_dir / "probe",
            )
            if gateway.usage is not None:
                await gateway.usage.load()
            policy = WorkerPolicy(config.workers, paths, run_dir)
            reader = WikiReader(paths.wiki_dir, paths.wiki_sections)
            lexicon = Lexicon(memory, reader, gateway, prompts, owner, config)
            people = People(memory, bus, speaker_embedder, owner, config)
            runs = SpeakerRuns(people, owner)
            cores = CoreNames()
            if resume is not None:
                people.restore(resume.people)
                cores.restore(resume.cores)
            startup.register("lexicon", lexicon.start)
            startup.register("people", people.load)
            worker = TaskWorker(
                gateway,
                lambda request: brain.context.for_task(request),
                config.workers,
                paths.wiki_dir,
                policy=policy,
                bus=bus,
                mode="auto" if config.claude.permissions == "auto" else "dontAsk",
            )
            pool = WorkerPool(
                worker,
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
                cores,
                root=paths.wiki_dir,
            )
            places = PlaceBook(
                PlaceStore(memory.database),
                memory.embedder,
                bus,
                root=paths.wiki_dir,
                trusted=config.workers.trusted_folders,
                ago=lambda ts, now: brain.personality.time.ago(ts, now),
            )
            intentions = Intentions(
                memory.database,
                propose=lambda proposal: controller.propose_speech(proposal),
                parse=lambda text: brain.personality.time.parse(text),
                time_text=lambda ts: brain.personality.time.local(ts).strftime("%a %d %b %H:%M"),
                conversation=lambda: brain.responder.origin,
                delivered=lambda since: memory.proposals.delivered_refs(since),
            )
            trigger = ReloadTrigger(lambda: ui.wait_reload(), lambda: ui.clear_reload())
            self_tools = SelfTools(trigger)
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
            shelf = FindingShelf(
                FindingStore(memory.database),
                memory.embedder,
                memory.turns,
                config.findings.min_cosine,
                config.character.decay_half_life_days["interest"] * 86400,
                ago=time_sense.ago,
            )
            reflector = Reflector(
                config,
                policy,
                gateway,
                bus,
                memory.thoughts,
                Calibration(
                    memory.thoughts,
                    memory.turns,
                    memory.memories,
                    config.reflection,
                    owner,
                ),
                pool,
                prompts,
                lambda: brain.context.constitution(),
                lambda: brain.context.reflection_blocks(),
                ConversationSummarizer(
                    gateway, prompts, config.responder.summary_budget_usd
                ).summarize,
                lambda query, since, until: brain.context.recall_deep(query, since, until),
                turns=memory.turns,
                speakers=runs,
                owner=owner,
                last_step=worker.last_step,
                extra=places.tools(),
                lines=[intentions.lines],
                wait=shelf.keep,
            )
            quiet = QuietHours(config.heartbeat.quiet_start, config.heartbeat.quiet_end)
            provenance = Provenance(
                memory.retriever,
                memory.memories,
                memory.turns,
                memory.tasks,
                memory.persons,
                day_text=lambda ts: f"{time_sense.local(ts):%a %d %b %Y}",
            )
            memory_tools = MemoryTools(
                memory.memories,
                memory.retriever,
                memory.turns,
                memory.persons,
                memory.embedder,
                provenance,
                off_record,
                bus,
                conversation=lambda: brain.responder.origin,
                speakers=runs,
            )
            night = Night(
                memory.database,
                memory.tasks,
                memory.heartbeats,
                pool.submit,
                quiet,
                time_sense,
                lambda: brain.responder.origin,
            )
            day_lines = DayLines(
                memory.conversations,
                memory.memories,
                memory.tasks,
                time_sense,
                owner,
                intentions.open,
                night.ready,
            )
            brain = Brain(
                config,
                gateway,
                memory,
                pool,
                vision,
                _frames(vision),
                bus,
                owner,
                policy=policy,
                lexicon=lexicon,
                listening=listening,
                people=people,
                speakers=runs,
                thoughts=reflector.thoughts,
                extra=[
                    *places.tools(),
                    *intentions.tools(),
                    *self_tools.tools,
                    *memory_tools.tools,
                    *night.tools(),
                    *shelf.tools(),
                ],
                places=places.brief,
                day=day_lines.lines,
                waiting=shelf.lines,
                off_record=lambda: off_record.on,
            )
            if resume is not None:
                brain.restore(resume.mind, resume.conversation_id)
                reflector.restore(resume.reflection, resume.conversation_id)
            character = Character(
                memory,
                memory.turns,
                memory.memories,
                gateway,
                prompts,
                brain.personality.core,
                pool.escalate,
                owner,
                config,
                time.time,
            )

            async def mute(muted: bool):
                if listening is not None:
                    listening.set_owner_muted(muted)

            typed = TypedMode()
            tts = SpeechOutput(config.tts, bus, self._output_stream) if self._voice else None
            speech_out = (
                SpeechRouter(
                    tts, TextSpeechOutput(lambda line: ui.write(line), config.tts, bus), typed
                )
                if self._voice
                else TextSpeechOutput(lambda line: ui.write(line), config.tts, bus)
            )
            ui = TerminalUI(
                bus,
                config.ui,
                UiSources(
                    turn=lambda: controller.view,
                    human=lambda: vision.latest_state() if vision is not None else None,
                    running=pool.running,
                    clause=lambda: speech_out.current_clause_text(),
                    connection_trouble=lambda: brain.responder.connection_trouble,
                    playing=lambda: speech_out.is_playing(),
                    systems=lambda: {**startup.systems, **shutdown.systems},
                ),
                paths.data_dir / "logs" / "native.log",
                mute if self._voice else None,
                lambda task_id: step_in.start(task_id),
            )
            step_in = StepInRunner(pool, ui, config.claude.config_dir)
            speech_in = smart_turn = None
            if self._voice:

                def load_vad():
                    nonlocal speech_in
                    speech_in = SpeechInput(
                        config.audio,
                        config.listen,
                        paths.models_dir,
                        bus,
                        lexicon.matcher,
                        lexicon.name_matcher,
                        speech_out.is_playing,
                        lambda: listening.muted,
                        self._input_stream,
                    )

                async def load_smart_turn():
                    nonlocal smart_turn
                    smart_turn = await asyncio.to_thread(
                        SmartTurnModel,
                        paths.models_dir / MODEL_FILE,
                        config.turns.smart_turn_threads,
                    )

                startup.register("vad", load_vad)
                startup.register("smart_turn", load_smart_turn)
            await startup.run()
            clock = ConversationClock(config.turns, bus, memory.conversations, memory.turns)
            calibration = paths.data_dir / "turn_calibration.json"
            controller = TurnController(
                config.turns,
                config.words,
                config.audio,
                config.heartbeat,
                bus,
                speech_in,
                speech_out,
                typed,
                runs,
                vision,
                brain.responder,
                reflector.thoughts,
                memory.turns,
                memory.pauses,
                memory.proposals,
                clock,
                smart_turn,
                FeatureExtractor(ProsodyMeter()),
                EndOfTurnPolicy(config.turns.eot, TurnCalibration.load(calibration)),
                PauseAudioStore(paths.data_dir / "pause_audio", config.turns.eot.pause_audio_cap),
                lambda now: quiet.contains(datetime.fromtimestamp(now)),
                cut_in=config.reflection.cut_in,
                off_record=lambda: off_record.on,
            )
            sleep = SleepAgent(gateway, memory, bus, owner, config, pool.escalate)
            lessons = LessonsConsolidator(gateway, memory, bus, owner, config, pool.escalate)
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
                    UsePass(memory).run,
                ],
                long=[],
                daily=[],
                weekly=[partial(_after, seeding, character.weekly), lessons.weekly],
                retention=people.retention,
            )
            jobs.long.extend([jobs.drain_end, gist_long.run])
            jobs.daily.extend(
                [
                    jobs.drain_end,
                    DailyPass(gateway, memory, prompts, gist_long, config).run,
                    lessons.nightly,
                    TurnCalibrator(memory.pauses, config.turns.eot, calibration).run,
                    jobs.retire_guests,
                    IdentityPass(
                        SpeakerCorrectionStore(memory.database), people.gallery, config.people
                    ).run,
                    lexicon.harvest,
                    character.duel,
                    character.accumulate,
                    character.export,
                    CorePass(memory.memories, config.memory).run,
                ]
            )
            jobs.daily.append(night.pursue)
            runner = MaintenanceRunner(
                config.sleep,
                bus,
                memory.kv,
                jobs,
                time.time,
                config.character.weekly_at,
                lambda: gateway.available,
            )
            opened = asyncio.Event()
            tasks.append(asyncio.create_task(controller.run(opened), name="controller"))
            tasks.append(asyncio.create_task(people.run(), name="people"))

            async def follow_roster():
                subscription = bus.subscribe(SpeakerLabelled, ConversationEnded)
                present: list[str] = []
                try:
                    async for event in subscription:
                        roster = [] if isinstance(event, ConversationEnded) else people.roster
                        ids = [person.person_id for person in roster]
                        if ids != present:
                            present = ids
                            await lexicon.set_present(roster)
                finally:
                    subscription.close()

            tasks.append(asyncio.create_task(follow_roster(), name="roster"))
            if listening is not None:
                tasks.append(asyncio.create_task(listening.run(), name="listening"))
            terminal = asyncio.create_task(ui.run(), name="terminal")
            reload_check = ReloadPreflight(paths.config_dir.parent)
            reload_watch = asyncio.create_task(
                ReloadWatch(
                    trigger.wait,
                    lambda: controller.view.state == "idle" and not step_in.active,
                    reload_check.check,
                    ui.show_system,
                    trigger.clear,
                ).run(),
                name="reload",
            )

            async def start_vision():
                await asyncio.to_thread(VisionModelFiles(paths.models_dir).ensure)
                await vision.start()

            def save_reload_state():
                reload_store.save(
                    ReloadState(
                        saved_ts=time.time(),
                        conversation_id=clock.conversation_id,
                        started_ts=clock.started_ts,
                        last_ts=clock.last_ts,
                        mind=brain.snapshot(),
                        reflection=reflector.snapshot(),
                        muted=listening is not None and listening.muted,
                        people=people.snapshot(),
                        tasks=pending_tasks,
                        cores=task_cores,
                        typed=typed.on,
                    )
                )
                logger.info("Reload state saved for {}", clock.conversation_id)

            async def end_conversation():
                nonlocal saved, failed
                if reloading:
                    save_reload_state()
                    return
                if clock.conversation_id is None:
                    return
                ended = await _attempt("Conversation end", clock.end())
                try:
                    await asyncio.wait_for(runner.drain_end(), MAINTENANCE_TIMEOUT_S)
                    saved = ended
                except TimeoutError:
                    logger.warning("Maintenance passes ran past {} s", MAINTENANCE_TIMEOUT_S)
                except Exception:
                    logger.exception("Maintenance passes failed")
                failed = failed or not saved

            async def close_workers():
                if reloading:
                    pending_tasks.extend(
                        TaskRequest.model_validate(
                            record.model_dump(include=set(TaskRequest.model_fields))
                        )
                        for record in pool.running()
                    )
                    task_cores.update(cores.snapshot())
                else:
                    deadline = time.monotonic() + WORKER_GRACE_S
                    while pool.running() and time.monotonic() < deadline:
                        await asyncio.sleep(0.1)
                await pool.close()

            async def start_mind():
                shutdown.register("maintenance", end_conversation)
                shutdown.register("mind", brain.close)
                shutdown.register("workers", close_workers)
                return await brain.start()

            if speech_in is not None:
                startup.register("parakeet", speech_in.load, speech_in.stop)
                startup.register("pocket_tts", tts.start, tts.close)
            startup.register("embedder", partial(asyncio.to_thread, embedder.load))
            if vision is not None:
                startup.register("vision", start_vision, vision.stop)
            startup.register("reflection", reflector.start, reflector.close)
            startup.register("mind", start_mind)
            startup.register_open("input", opened.set, partial(controller.barge_in, "key"))
            if speech_in is not None:
                startup.register_open(
                    "microphone", speech_in.open, partial(speech_in.set_muted, True)
                )
            if config.heartbeat.enabled:
                topics = WikiTopics(
                    paths.wiki_dir,
                    paths.wiki_sections,
                    embedder,
                    config.character.accumulation["cluster_cosine"],
                )
                heartbeat = Heartbeat(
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
                        policy=policy,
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
                    wait=shelf.keep,
                )

                def start_heartbeat():
                    tasks.append(asyncio.create_task(heartbeat.run(), name="heartbeat"))

                startup.register_open("heartbeat", start_heartbeat)
            await startup.run()
            if resume is None:
                await places.survey_if_empty(pool.submit)
            loop_watch.start()
            shutdown.register("loop_watch", loop_watch.stop)
            shutdown.register("step_in", step_in.close)
            background = {
                "memory": memory.run(),
                "loop_watch": loop_watch.run(),
                "clock": clock.run(),
                "maintenance": runner.run(),
                "signals": TurnSignalDetector(
                    bus, memory.turns, memory.personality, embedder
                ).run(),
                "workers_idle": pool.run_idle_close(),
                "places": places.follow(),
                "intentions": intentions.run(),
                "off_record": off_record.follow(),
                "night": night.run(),
                "workers_watch": WorkerSupervisor(
                    worker, bus, config.workers.quiet_s
                ).run(),
            }
            if gateway.usage is not None:
                background["usage"] = gateway.usage.run(gateway.probe)
            tasks += [asyncio.create_task(run, name=name) for name, run in background.items()]
            if resume is not None:
                await asyncio.sleep(0)
                if resume.conversation_id is not None:
                    clock.resume(resume.conversation_id, resume.started_ts, resume.last_ts)
                if listening is not None and resume.muted:
                    listening.set_owner_muted(True)
                typed.on = resume.typed
                for request in resume.tasks:
                    await pool.submit(request)
                if resume.conversation_id is not None:
                    ui.show_history(await memory.turns.conversation(resume.conversation_id))
                logger.info(
                    "Resumed conversation {} with {} tasks",
                    resume.conversation_id,
                    len(resume.tasks),
                )
            logger.info("Jarvis started in {} mode", "voice" if self._voice else "text")
            done, _ = await asyncio.wait(
                [terminal, reload_watch, *tasks], return_when=asyncio.FIRST_COMPLETED
            )
            reloading = reload_watch in done
            stopped = [task for task in done if task not in (terminal, reload_watch)]
            for task in stopped:
                logger.opt(exception=task.exception()).error("{} stopped", task.get_name())
            terminal.cancel()
            reload_watch.cancel()
            await asyncio.gather(terminal, reload_watch, return_exceptions=True)
            failed = bool(stopped)
            if reloading and not stopped:
                return RELOAD_CODE
            reloading = False
            return 1 if stopped else 0
        finally:
            try:
                if terminal is not None:
                    ui.show_closing()
                shutdown.register("background", cancel_tasks)
                await shutdown.run()
                logger.info("Jarvis stopped")
            finally:
                if terminal is not None:
                    line = "Jarvis stopped."
                    if saved:
                        line = "Jarvis stopped; the conversation is saved."
                    if failed:
                        line += f" Errors are logged in {paths.data_dir / 'logs' / 'jarvis.log'}."
                    await ui.close("Reloading..." if reloading else line, fade=not reloading)


async def _after(first: asyncio.Task[Any], job: Callable[[], Awaitable[Any]]):
    await asyncio.wait([first])
    await job()


def _frames(
    vision: VisionService | None,
) -> Callable[[int], list[tuple[float, np.ndarray]]] | None:
    if vision is None:
        return None
    return lambda n: [(frame.ts, frame.rgb) for frame in vision.recent_frames(n)]
