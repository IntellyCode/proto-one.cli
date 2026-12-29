import asyncio
import time

from loguru import logger

from jarvis.app.app_parts import AppParts
from jarvis.app.loop_watch import STALL_S, LoopWatch
from jarvis.app.reload_store import ReloadStore
from jarvis.app.shutdown import Shutdown
from jarvis.app.startup import Startup
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.lexicon import Lexicon
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.machine.machine import Machine
from jarvis.memory import MemoryStore
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.time_sense import TimeSense
from jarvis.sdk import ClaudeGateway
from jarvis.speech.speech_output import SYSTEMS
from jarvis.tools import Access

DATA_FOLDERS = (
    "agents",
    "backups",
    "echo_dumps",
    "logs",
    "memory",
    "run",
    "utterance_dumps",
    "workspace",
)
"""The folders Jarvis keeps in its data folder, made before the first session opens."""


class CoreBuilder:
    """Builds the core of a run: the bus, memory, the startup and shutdown, and the gateway.

    `build` sets the parts that need no database; `open` opens the database and sets the parts
    built on memory. `build` sets the run's `Access`: Jarvis's root and workspace are read,
    and written too under `claude.permissions: auto`.
    """

    def __init__(self, config: JarvisConfig, voice: bool, machine: Machine):
        self._config = config
        self._voice = voice
        self._machine = machine

    def build(self, parts: AppParts):
        """Sets the parts every later builder reads, and the startup's declared systems.

        Args:
            parts: The run's parts; this builder sets its own on them.
        """
        config = self._config
        paths = config.paths
        run_dir = paths.data_dir / "run"
        parts.loop_watch = LoopWatch(STALL_S, paths.data_dir / "logs" / "stalls.log")
        roots = [paths.wiki_dir, paths.workspace_dir]
        parts.access = Access(
            roots,
            roots if config.claude.permissions == "auto" else [],
            config.access.deny_read,
            paths.data_dir,
            paths.workspace_dir,
            cwd=run_dir / "responder",
        )
        parts.bus = EventBus(asyncio.get_running_loop())
        parts.embedder = self._machine.embedder
        parts.memory = MemoryStore(config)
        parts.owner = OwnerName(parts.memory.kv)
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
            *(("embedder",) if parts.embedder is not None else ()),
            "mind",
            "input",
            *(("microphone",) if self._voice else ()),
        )
        parts.reload_store = ReloadStore(run_dir / "reload.json")
        parts.resume = parts.reload_store.take(time.time())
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
            memory.runs,
            parts.bus,
            config.usage,
            memory.kv,
            parts.owner,
            parts.prompts.file("usage_probe"),
            run_dir / "probe",
            access=parts.access,
        )
        if parts.gateway.usage is not None:
            await parts.gateway.usage.load()
        for name in DATA_FOLDERS:
            (paths.data_dir / name).mkdir(mode=0o700, parents=True, exist_ok=True)
        parts.lexicon = Lexicon(paths.data_dir, config.lexicon, OrdinaryWords(paths.models_dir))

        async def load_lexicon():
            await parts.lexicon.start()
            if parts.owner.name is not None:
                await parts.lexicon.add_name(parts.owner.name)

        parts.startup.register("lexicon", load_lexicon)
