import asyncio
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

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
from jarvis.intentions import Intentions
from jarvis.memory import MemoryStore
from jarvis.notes import Notes
from jarvis.personality import Personality
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.preset import default_preferences_path
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.reflector import Reflector
from jarvis.sdk import ClaudeGateway
from jarvis.skills.skills import BUNDLED_PLUGIN
from jarvis.tools import Access, Tool

if TYPE_CHECKING:
    from jarvis.reflex import Reflex
    from jarvis.turns.notices import Notices

ALWAYS_LOADED = frozenset(
    {
        "speak",
        "mute",
        "chime",
        "reload",
        "lexicon_correct",
        "hold_intention",
        "drop_intention",
        "recall_thread",
        "safari_tabs",
        "safari_read",
        "safari_find",
        "safari_links",
        "safari_bookmarks",
        "safari_open",
        "safari_navigate",
        "safari_scroll",
        "safari_click",
        "safari_fill",
        "safari_submit",
        "safari_upload",
        "safari_close_tab",
        "safari_js",
    }
)
"""The `jarvis` tools whose schemas load with every session, beside those `ToolSearch` loads; a
name absent from the run is skipped."""


class Brain:
    """System 1: personality, context, tools and responder, wired.

    `responder` implements `ResponderPort`. `owner` is loaded before the brain is built.
    `unplayed_s` reads the seconds of audio still to play, which pace the `speak` tool. `listening`
    is the app's one `Listening` gate in voice mode. `notices` holds the news the next query
    carries. `access` gives the folders System 1 writes, `tool_summary` the app lines of its prompt.
    `notes` are what Jarvis knows about the owner, and `intentions` what it holds for later. `extra`
    tools are served beside the responder's own, and `sections` are further sections of the session
    prompt, as `ContextAssembler` takes them. `chrome` opens the Claude in Chrome integration,
    `plugins` are the skill plugin roots, and `reflex` gives each draft its opener. `reflector` runs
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
        access: Access,
        tool_summary: str,
        notes: Notes,
        intentions: Intentions,
        listening: ListeningPort | None = None,
        notices: "Notices | None" = None,
        extra: Sequence[Tool] = (),
        chrome: Callable[[], Awaitable[bool]] | None = None,
        plugins: list[Path] | None = None,
        reflex: "Reflex | None" = None,
        sections: Sequence[Callable[[], str]] = (),
    ):
        run_dir = config.paths.data_dir / "run"
        prompts = PromptLibrary(
            config.paths.config_dir / "prompts", run_dir, owner, config.listen.name
        )
        self.personality = Personality(config, memory, owner)
        self.context = ContextAssembler(
            self.personality,
            memory.turns,
            prompts,
            owner,
            config,
            tool_summary,
            notes,
            intentions.held,
            listening,
            sections,
        )
        self.ledger = SpeechLedger()
        speak = SpeakTools(self.ledger, unplayed_s, config.speech.speak_queue_s)
        self.tools = JarvisTools(
            lambda name, args, result: self.responder.record_action(name, args, result),
            tool_timeout_s=config.claude.tool_timeout_s,
            listening=listening,
            extra=[*speak.tools, *extra],
            always_loaded=ALWAYS_LOADED,
        )
        self.exchanges = ExchangeSummarizer(
            bus,
            gateway,
            prompts,
            memory.exchanges,
            memory.turns,
            config.responder.exchange_budget_usd,
        )
        self._notes = notes
        self.reflector = Reflector(
            gateway,
            prompts,
            memory.turns,
            memory.exchanges,
            memory.kv,
            notes,
            intentions,
            config.memory_file,
            owner,
            config.listen.name,
            self.personality.core,
            BUNDLED_PLUGIN,
            default_preferences_path(config.paths.config_dir, config.personality.preset),
            self.personality.time,
        )
        self.responder = Responder(
            gateway,
            self.context,
            self.tools,
            ConversationSummarizer(gateway, prompts, config.responder.summary_budget_usd),
            config.responder,
            run_dir / "policy" / "read.settings.json",
            bus,
            run_dir / "responder",
            owner,
            ledger=self.ledger,
            turns=config.turns,
            plugins=plugins or [],
            notices=notices,
            chrome=chrome,
            write_roots=access.write,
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
            self._notes.create()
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
