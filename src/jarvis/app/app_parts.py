import asyncio
from typing import Any

from jarvis.app.loop_watch import LoopWatch
from jarvis.app.reload_state import ReloadState
from jarvis.app.reload_store import ReloadStore
from jarvis.app.reload_trigger import ReloadTrigger
from jarvis.app.shutdown import Shutdown
from jarvis.app.shutdown_trigger import ShutdownTrigger
from jarvis.app.startup import Startup
from jarvis.audio import SpeechInput
from jarvis.audio.listening import Listening
from jarvis.brain import Brain
from jarvis.brain.approval_gate import ApprovalGate
from jarvis.bus import EventBus
from jarvis.character import Character
from jarvis.contracts import TypedMode
from jarvis.cores import CoreNames
from jarvis.findings import FindingShelf
from jarvis.heartbeat import Heartbeat
from jarvis.heartbeat.quiet_hours import QuietHours
from jarvis.heartbeat.reading_switch import ReadingSwitch
from jarvis.heartbeat.steers import Steers
from jarvis.heartbeat.wiki_list import WikiList
from jarvis.intentions import Intentions
from jarvis.lexicon import Lexicon
from jarvis.mac import Mac
from jarvis.memory import MemoryStore
from jarvis.memory.embedder import Embedder
from jarvis.night import Night
from jarvis.people import People
from jarvis.people.owner_name import OwnerName
from jarvis.people.speaker_embedder import SpeakerEmbedder
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.time_sense import TimeSense
from jarvis.places import PlaceBook
from jarvis.places.file_search import FileSearch
from jarvis.reflection import Reflector
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.sessions import Sessions
from jarvis.show import Show
from jarvis.skills.learned_skills import LearnedSkills
from jarvis.skills.skills import Skills
from jarvis.sleep.maintenance_runner import MaintenanceRunner
from jarvis.speech import SpeechOutput
from jarvis.speech.speech_router import SpeechRouter
from jarvis.speech.text_speech_output import TextSpeechOutput
from jarvis.speech.wake_cue import WakeCue
from jarvis.turns import TurnController
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.off_record import OffRecord
from jarvis.turns.riders import Riders
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.ui import TerminalUI
from jarvis.vision import VisionService
from jarvis.wiki import WikiReader
from jarvis.workers import WorkerPool
from jarvis.workers.task_worker import TaskWorker


class AppParts:
    """The components of one run, set in build order; the wiring lambdas read them at call time.

    Each attribute is set by the builder that constructs it; reading an attribute before its
    builder ran raises `AttributeError`.
    """

    loop_watch: LoopWatch
    bus: EventBus
    embedder: Embedder
    memory: MemoryStore
    owner: OwnerName
    time_sense: TimeSense
    off_record: OffRecord
    prompts: PromptLibrary
    shutdown: Shutdown
    startup: Startup
    reload_store: ReloadStore
    resume: ReloadState | None
    tasks: list[asyncio.Task[Any]]
    dropping: set[asyncio.Task[Any]]
    seeding: asyncio.Task[Any] | None
    speaker_embedder: SpeakerEmbedder | None
    gateway: ClaudeGateway
    policy: WorkerPolicy
    file_search: FileSearch
    wikis: WikiList
    reader: WikiReader
    lexicon: Lexicon
    people: People
    runs: SpeakerRuns
    riders: Riders
    cores: CoreNames
    mac: Mac
    gate: ApprovalGate
    worker: TaskWorker
    pool: WorkerPool
    show: Show
    places: PlaceBook
    intentions: Intentions
    trigger: ReloadTrigger
    reading: ReadingSwitch
    steers: Steers
    shutdown_trigger: ShutdownTrigger
    vision: VisionService | None
    sessions: Sessions | None
    listening: Listening | None
    shelf: FindingShelf
    reflector: Reflector
    quiet: QuietHours
    night: Night
    skills: Skills
    learned_skills: LearnedSkills
    brain: Brain
    character: Character
    typed: TypedMode
    tts: SpeechOutput | None
    wake_cue: WakeCue | None
    speech_out: SpeechRouter | TextSpeechOutput
    ui: TerminalUI
    speech_in: SpeechInput | None
    clock: ConversationClock
    controller: TurnController
    runner: MaintenanceRunner
    heartbeat: Heartbeat
