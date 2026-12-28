import asyncio
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.exchange_summarizer import ExchangeSummarizer
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder import Responder
from jarvis.brain.speak_tools import SpeakTools
from jarvis.brain.speech_ledger import SpeechLedger
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import HandoverState, ListeningPort, SystemPhase
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory import MemoryStore
from jarvis.memory.memory_folder import MemoryFolder
from jarvis.memory.thread_folder import ThreadFolder
from jarvis.personality import Personality
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.preset import default_preferences_path
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.reflector import Reflector
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.signals.reply_reader import ReplyReader
from jarvis.skills.skills import BUNDLED_PLUGIN
from jarvis.voice import Voice

if TYPE_CHECKING:
    from jarvis.reflex import Reflex
    from jarvis.turns.notices import Notices


class Brain:
    """System 1: personality, context, tools, responder and voice, wired.

    `responder` implements `ResponderPort` and `voice` reads its answer sentences into spoken
    clauses. `owner` is loaded before the brain is built. `unplayed_s` reads the seconds of audio
    still to play, which pace the `speak` tool. `listening` is the app's one `Listening` gate in
    voice mode. `notices` holds the news the next query carries. `policy` gives System 1's session
    its deny patterns and settings file, `tool_summary` the app lines of its prompt, `held` the
    clock intentions of its prompt. `extra` tools are served beside the responder's own; `judged`
    names those the permission classifier judges under `claude.permissions: auto`. `chrome` opens
    the Claude in Chrome integration, `write_roots` are the folders written under `auto`,
    `plugins` the skill plugin roots, and `reflex` gives each draft its opener. `reflector` runs
    at `close`, at each handover and at `start`.
    """

    def __init__(
        self,
        config: JarvisConfig,
        gateway: ClaudeGateway,
        memory: MemoryStore,
        bus: EventBus,
        owner: OwnerName,
        unplayed_s: Callable[[], float],
        *,
        policy: WorkerPolicy,
        tool_summary: str,
        held: Callable[[], Awaitable[list[str]]],
        listening: ListeningPort | None = None,
        notices: "Notices | None" = None,
        extra: Sequence[SdkMcpTool[Any]] = (),
        chrome: Callable[[], Awaitable[bool]] | None = None,
        write_roots: list[Path] | None = None,
        plugins: list[Path] | None = None,
        judged: frozenset[str] = frozenset(),
        reflex: "Reflex | None" = None,
    ):
        run_dir = config.paths.data_dir / "run"
        prompts = PromptLibrary(
            config.paths.config_dir / "prompts", run_dir, owner, config.listen.name
        )
        self.personality = Personality(config, memory, owner)
        threads = ThreadFolder(config.paths.data_dir / "memory" / "threads")
        self.context = ContextAssembler(
            self.personality,
            memory.turns,
            prompts,
            owner,
            config,
            tool_summary,
            threads,
            held,
            listening,
        )
        self.ledger = SpeechLedger()
        speak = SpeakTools(self.ledger, unplayed_s, config.speech.speak_queue_s)
        self.tools = JarvisTools(
            lambda name, args, result: self.responder.record_action(name, args, result),
            tool_timeout_s=config.claude.tool_timeout_s,
            listening=listening,
            extra=[*speak.tools, *extra],
            judged=judged,
            always_loaded=frozenset(config.responder.always_loaded),
        )
        self.voice = Voice(ReplyReader())
        self.exchanges = ExchangeSummarizer(
            bus,
            gateway,
            prompts,
            memory.exchanges,
            memory.turns,
            config.responder.exchange_budget_usd,
        )
        folder = MemoryFolder(
            config.paths.data_dir / "memory",
            config.owner_skills_dir,
            config.memory_file.max_chars,
        )
        self._folder = folder
        self.reflector = Reflector(
            gateway,
            prompts,
            memory.turns,
            memory.exchanges,
            memory.kv,
            folder,
            threads,
            IntentionStore(memory.database),
            config.memory_file,
            owner,
            config.listen.name,
            self.personality.core,
            BUNDLED_PLUGIN,
            default_preferences_path(config.paths.config_dir, config.personality.preset),
            self.personality.time.parse,
        )
        self.responder = Responder(
            gateway,
            self.context,
            self.tools,
            ConversationSummarizer(gateway, prompts, config.responder.summary_budget_usd),
            config.responder,
            [config.paths.wiki_dir, config.paths.workspace_dir],
            policy.deny(),
            policy.write("read"),
            bus,
            run_dir / "responder",
            owner,
            voice=self.voice,
            ledger=self.ledger,
            turns=config.turns,
            plugins=plugins or [],
            notices=notices,
            chrome=chrome,
            write_roots=write_roots,
            learn=self.reflector.start,
            reflex=reflex,
        )
        self._keeps_memory = config.memory_file.enabled
        self._restored = False
        self._summaries: asyncio.Task[None] | None = None

    async def start(self) -> SystemPhase:
        """Starts exchange summaries, creates a missing memory file, opens System 1.

        A start that restored no reload state also runs the reflector's catch-up in the
        background.

        Returns:
            The responder's phase, as `Responder.start`.
        """
        self._summaries = asyncio.create_task(self.exchanges.run())
        if self._keeps_memory:
            self._folder.create()
        if not self._restored:
            self.reflector.start()
        return await self.responder.start()

    def snapshot(self) -> HandoverState:
        """Returns the history of the responder."""
        return self.responder.snapshot()

    def restore(self, state: HandoverState, conversation_id: str):
        """Sets the history of the responder and its conversation, before `start`."""
        self.responder.restore(state, conversation_id)
        self._restored = True

    async def close(self, reloading: bool):
        """Stops the summary intake, closes the responder and runs the pass.

        The running summaries finish first, up to their guard. The reflector runs unless
        `reloading`.
        """
        if self._summaries is not None:
            self._summaries.cancel()
            await asyncio.gather(self._summaries, return_exceptions=True)
        await self.responder.close()
        await self.exchanges.drain()
        if not reloading:
            await self.reflector.close()
