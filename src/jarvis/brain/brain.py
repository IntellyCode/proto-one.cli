import asyncio
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.exchange_summarizer import ExchangeSummarizer
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.memory_seed import MemorySeed
from jarvis.brain.reflector import Reflector
from jarvis.brain.responder import Responder
from jarvis.brain.room import Room
from jarvis.brain.speak_tools import SpeakTools
from jarvis.brain.speech_ledger import SpeechLedger
from jarvis.brain.speech_notice import SpeechNotice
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
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.signals.reply_reader import ReplyReader
from jarvis.skills.skills import BUNDLED_PLUGIN
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.voice import Voice

if TYPE_CHECKING:
    from jarvis.reflex import Reflex
    from jarvis.turns.riders import Riders


class Brain:
    """System 1: personality, context, tools, responder and voice, wired.

    `responder` implements `ResponderPort`, with the `hearing` notes, and writes the words the
    room hears; `voice` reads its answer sentences into spoken clauses through one `ReplyReader`.
    `owner` is the app's `OwnerName`, loaded before the brain is built. `unplayed_s` reads the
    seconds of audio the speech output has still to play, which pace the `speak` tool; the brain
    wires the tool with the speech ledger, the room and the notices of the speech lines, and
    `start()` and `close()` run the room's following of the speech events. `listening` gives the
    responder its `mute` tool, gives the turn context its woken-by-name line, and is the app's
    one `Listening` gate in voice mode. `speakers`, the `SpeakerRuns` the turn controller fills,
    gives the responder the words of each turn joined with the speech held before it. `riders`
    holds the items that ride with the responder's next query. `policy` gives System 1's session
    its deny patterns and the settings file that carries them. `tool_summary` is the app lines the
    session prompt carries. `extra` tools are served beside the responder's own; `judged` names
    the tools the permission classifier judges under `claude.permissions: auto`. `chrome` opens
    the session with the Claude in Chrome integration, and `write_roots` are the folders it writes
    in under `claude.permissions: auto`. `plugins` are the plugin roots System 1 and its subagents
    load their skills from. `reflector` keeps the owner's memory file, skills and threads; it runs
    at `close`, at each handover, and at `start` to catch up turns a cut-short run left. `held`
    gives the session prompt the clock intentions Jarvis holds. `reflex` gives the responder its
    opener for each listening reply.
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
        speakers: SpeakerRuns | None = None,
        riders: "Riders | None" = None,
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
        self.room = Room(bus)
        notice = SpeechNotice(owner)
        speak = SpeakTools(self.ledger, notice, unplayed_s, config.speech.speak_queue_s)
        self.tools = JarvisTools(
            lambda name, args, result: self.responder.record_action(name, args, result),
            tool_timeout_s=config.claude.tool_timeout_s,
            listening=listening,
            extra=[*speak.tools, *extra],
            judged=judged,
            always_loaded=frozenset(config.responder.always_loaded),
        )
        self.voice = Voice(ReplyReader())
        self.hearing = HearingNotes(bus, config.audio.unsure_confidence)
        self.exchanges = ExchangeSummarizer(
            bus,
            gateway,
            prompts,
            memory.exchanges,
            config.responder.exchange_budget_usd,
        )
        folder = MemoryFolder(
            config.paths.data_dir / "memory",
            config.owner_skills_dir,
            config.memory_file.max_chars,
        )
        self.memory_seed = MemorySeed(
            gateway,
            prompts,
            memory.turns,
            memory.kv,
            folder,
            config.memory_file,
            owner,
            config.listen.name,
            config.paths.data_dir / "jarvis.db",
        )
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
        )
        self.responder = Responder(
            gateway,
            self.context,
            self.tools,
            ConversationSummarizer(gateway, prompts, config.responder.summary_budget_usd),
            self.hearing,
            config.responder,
            [config.paths.wiki_dir, config.paths.workspace_dir],
            policy.deny(),
            policy.write("read"),
            bus,
            run_dir / "responder",
            owner,
            voice=self.voice,
            ledger=self.ledger,
            notice=notice,
            room=self.room,
            turns=config.turns,
            plugins=plugins or [],
            speakers=speakers,
            riders=riders,
            chrome=chrome,
            write_roots=write_roots,
            learn=self.reflector.start,
            reflex=reflex,
        )
        self._seed = config.memory_file.enabled
        self._restored = False
        self._listening: asyncio.Task[None] | None = None
        self._summaries: asyncio.Task[None] | None = None

    async def start(self) -> SystemPhase:
        """Starts hearing notes and exchange summaries, seeds a missing memory file, opens System 1.

        A start that restored no reload state also runs the reflector's catch-up in the
        background.

        Returns:
            The responder's phase, as `Responder.start`.
        """
        self.room.start()
        self._listening = asyncio.create_task(self.hearing.run())
        self._summaries = asyncio.create_task(self.exchanges.run())
        if self._seed:
            await self.memory_seed.run()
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
        """Stops hearing and the summary intake, closes the responder and runs the pass.

        The running summaries finish first, up to their guard. The reflector runs unless
        `reloading`.
        """
        tasks = [task for task in (self._listening, self._summaries) if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.responder.close()
        await self.room.close()
        await self.exchanges.drain()
        if not reloading:
            await self.reflector.close()
