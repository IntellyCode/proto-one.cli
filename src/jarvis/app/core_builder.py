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
from jarvis.lexicon import Lexicon
from jarvis.memory import MemoryStore
from jarvis.memory.embedder import Embedder
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.time_sense import TimeSense
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.speech.speech_output import SYSTEMS
from jarvis.turns.speaker_runs import SpeakerRuns


class CoreBuilder:
    """Builds the core of a run: the bus, memory, the startup and shutdown, and the gateway.

    `build` sets the loop watch, the bus, the memory text embedder, the memory store, the owner's
    name, the time sense, the prompt library, `Shutdown`, `Startup` with every system it
    declares, the reload store with the saved state it takes, and the empty holders of the
    background tasks. `open` reads those parts, runs the first startup round (the database), then
    creates the workspace folder (`paths.workspace_dir`), sets the gateway with its usage
    gate, the session policy, the lexicon and the speaker runs,
    and registers the lexicon for the second round.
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
            parts.memory.turns, parts.memory.conversations, config.time.timezone, parts.owner
        )
        parts.prompts = PromptLibrary(
            paths.config_dir / "prompts", run_dir, parts.owner, config.listen.name
        )
        parts.shutdown = Shutdown(parts.bus)
        parts.startup = Startup(parts.bus, parts.shutdown)
        parts.startup.declare(
            "database",
            "lexicon",
            *(("vad", "parakeet", SYSTEMS[config.tts.engine]) if self._voice else ()),
            "embedder",
            "mind",
            "input",
            *(("microphone",) if self._voice else ()),
        )
        parts.reload_store = ReloadStore(run_dir / "reload.json")
        parts.resume = parts.reload_store.take(time.time(), config.turns.conversation_idle_s)
        parts.tasks = []
        parts.dropping = set()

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
            orphans = await memory.conversations.close_orphans(
                time.time(), None if parts.resume is None else parts.resume.conversation_id
            )
            if orphans:
                logger.info("Closed orphaned conversations {}", orphans)

        parts.startup.register("database", open_database, memory.close)
        await parts.startup.run()
        parts.gateway = ClaudeGateway(
            config.claude,
            config.budget,
            memory.runs,
            parts.bus,
            config.usage,
            memory.kv,
            parts.owner,
            parts.prompts.file("usage_probe"),
            run_dir / "probe",
            tool_log_chars=config.logging.tool_result_chars,
        )
        if parts.gateway.usage is not None:
            await parts.gateway.usage.load()
        paths.workspace_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        parts.policy = WorkerPolicy(config.access, paths, run_dir)
        parts.lexicon = Lexicon(memory, parts.owner, config)
        parts.runs = SpeakerRuns(parts.owner)
        parts.startup.register("lexicon", parts.lexicon.start)
