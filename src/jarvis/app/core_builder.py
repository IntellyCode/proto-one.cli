import asyncio
import time

from loguru import logger

from jarvis.app.app_parts import AppParts
from jarvis.app.loop_watch import LoopWatch
from jarvis.app.reload_store import ReloadStore
from jarvis.app.shutdown import Shutdown
from jarvis.app.startup import Startup
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.cores import CoreNames
from jarvis.heartbeat.wiki_list import WikiList
from jarvis.lexicon import Lexicon
from jarvis.memory import MemoryStore
from jarvis.memory.embedder import Embedder
from jarvis.people import People
from jarvis.people.owner_name import OwnerName
from jarvis.people.speaker_embedder import MODEL_FILE as SPEAKER_MODEL_FILE
from jarvis.people.speaker_embedder import SpeakerEmbedder
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.time_sense import TimeSense
from jarvis.places.file_search import FileSearch
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.sleep.core_pass import CorePass
from jarvis.speech.speech_output import SYSTEMS
from jarvis.turns.off_record import OffRecord
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.wiki import WikiReader


class CoreBuilder:
    """Builds the core of a run: the bus, memory, the startup and shutdown, and the gateway.

    `build` sets the loop watch, the bus, the memory text embedder, the memory store, the owner's
    name, the time sense, the off-record switch, the prompt library, `Shutdown`, `Startup` with
    every system it declares, the reload store with the saved state it takes, and the empty
    holders of the background tasks. `open` reads those parts, runs the first startup round (the
    database and the speaker embedder), then sets the gateway with its usage gate, the worker
    policy, the file search, the wiki list, the wiki reader, the lexicon, `People`, the speaker
    runs and the core names, restores the people and the cores from the saved state, and registers
    the lexicon and the people for the second round.
    """

    def __init__(self, config: JarvisConfig, voice: bool):
        self._config = config
        self._voice = voice

    def build(self, parts: AppParts):
        """Sets the parts every later builder reads, and the startup's declared systems.

        Args:
            parts: The run's parts; this builder sets its own on them.
        """
        config = self._config
        paths = config.paths
        run_dir = paths.data_dir / "run"
        parts.loop_watch = LoopWatch(
            config.turns.loop_stall_s, paths.data_dir / "logs" / "stalls.log"
        )
        parts.bus = EventBus(asyncio.get_running_loop())
        parts.embedder = Embedder(config.memory.embed_model, paths.models_dir)
        parts.memory = MemoryStore(config, parts.bus, parts.embedder)
        parts.owner = OwnerName(parts.memory.persons)
        parts.time_sense = TimeSense(
            parts.memory.turns,
            parts.memory.conversations,
            parts.memory.heartbeats,
            config.time.timezone,
            parts.owner,
        )
        parts.off_record = OffRecord(parts.bus)
        parts.prompts = PromptLibrary(
            paths.config_dir / "prompts", run_dir, parts.owner, config.listen.name
        )
        parts.shutdown = Shutdown(parts.bus)
        parts.startup = Startup(parts.bus, parts.shutdown)
        parts.startup.declare(
            "database",
            "speaker_embedder",
            "lexicon",
            "people",
            *(("vad", "smart_turn", "parakeet", SYSTEMS[config.tts.engine]) if self._voice else ()),
            "embedder",
            *(("vision",) if config.vision.enabled else ()),
            "mind",
            "reflection",
            "input",
            *(("microphone",) if self._voice else ()),
            *(("heartbeat",) if config.heartbeat.enabled else ()),
        )
        parts.reload_store = ReloadStore(run_dir / "reload.json")
        parts.resume = parts.reload_store.take(time.time(), config.turns.conversation_idle_s)
        parts.tasks = []
        parts.dropping = set()
        parts.seeding = None

    async def open(self, parts: AppParts):
        """Runs the first startup round, then sets the gateway and the parts built on memory.

        Args:
            parts: The run's parts, with the parts of `build` set.
        """
        config = self._config
        paths = config.paths
        run_dir = paths.data_dir / "run"
        memory = parts.memory

        async def open_database():
            await memory.open()
            await parts.owner.load()
            await CorePass(memory.memories, config.memory).run()
            orphans = await memory.conversations.close_orphans(
                time.time(), None if parts.resume is None else parts.resume.conversation_id
            )
            if orphans:
                logger.info("Closed orphaned conversations {}", orphans)
            rearmed = await memory.conversations.rearm(config.sleep.ingest_max_attempts - 1)
            if rearmed:
                logger.info("Parked conversations get one more pass: {}", rearmed)

        speaker_model = paths.models_dir / SPEAKER_MODEL_FILE
        parts.speaker_embedder = None

        async def load_speaker_embedder():
            if not speaker_model.exists():
                logger.warning("Speaker model {} absent", speaker_model)
                return "failed", "model file absent; every speaker is the owner, assumed"
            parts.speaker_embedder = await asyncio.to_thread(SpeakerEmbedder, speaker_model)

        parts.startup.register("database", open_database, memory.close)
        parts.startup.register("speaker_embedder", load_speaker_embedder)
        await parts.startup.run()
        parts.gateway = ClaudeGateway(
            config.claude,
            config.budget,
            memory.runs,
            parts.bus,
            config.usage,
            memory.kv,
            parts.owner,
            parts.prompts.file("sentence_check"),
            run_dir / "probe",
            tool_log_chars=config.logging.tool_result_chars,
        )
        if parts.gateway.usage is not None:
            await parts.gateway.usage.load()
        parts.policy = WorkerPolicy(config.access, config.workers, paths, run_dir)
        parts.file_search = FileSearch(
            paths.wiki_dir,
            [paths.data_dir],
            config.access.deny_read,
            config.heartbeat.find_files_top,
            config.heartbeat.list_folder_top,
            config.heartbeat.recent_days,
        )
        parts.wikis = WikiList(
            paths.wiki_dir,
            parts.file_search,
            memory.kv,
            remember=lambda path, what: parts.places.remember(path, what),
        )
        parts.reader = WikiReader(paths.wiki_dir, parts.wikis.current)
        parts.lexicon = Lexicon(
            memory, parts.reader, parts.gateway, parts.prompts, parts.owner, config
        )
        parts.people = People(memory, parts.bus, parts.speaker_embedder, parts.owner, config)
        parts.runs = SpeakerRuns(parts.people, parts.owner, config.people.short_run_s)
        parts.cores = CoreNames()
        if parts.resume is not None:
            parts.people.restore(parts.resume.people)
            parts.cores.restore(parts.resume.cores)
        parts.startup.register("lexicon", parts.lexicon.start)
        parts.startup.register("people", parts.people.load)
