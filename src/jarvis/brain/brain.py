import asyncio
from collections.abc import Callable

import numpy as np

from jarvis.brain.aside_validator import AsideValidator
from jarvis.brain.bridge_generator import BridgeGenerator
from jarvis.brain.bridge_validator import BridgeValidator
from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder import Responder
from jarvis.brain.thinking_narrator import ThinkingNarrator
from jarvis.brain.voice_traits import VoiceTraits
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import FaceSourcePort, TaskPort
from jarvis.lexicon import Lexicon
from jarvis.memory import MemoryStore
from jarvis.personality import Personality
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway


class Brain:
    """The mind and its Haiku voice: personality, context, tools, responder and bridge, wired.

    `responder` implements `ResponderPort`, with the thinking `narrator`, the bridge as its
    router and the `hearing` notes; `bridge` implements `BridgePort` and is None when the bridge
    is disabled in the configuration. The narrator and the bridge run in `<data_dir>/run/bridge`
    with their prompts `narrator.md` and `bridge.md`, and both read Jarvis's voice from
    `VoiceTraits`, the `character.prompt.voice_items` strongest habit and writing traits. The
    narrator reads whether Jarvis is speaking from `playing`.
    `context.for_task` builds worker task prompts. The
    app passes the shared `Lexicon` as `lexicon`, which gives the responder its `lexicon_correct`
    tool and the session prompt its terms line; without it both are absent. `frames` is the
    camera frame provider of the camera stage, which gives the responder its `look` tool.
    """

    def __init__(
        self,
        config: JarvisConfig,
        gateway: ClaudeGateway,
        memory: MemoryStore,
        tasks: TaskPort,
        faces: FaceSourcePort | None,
        frames: Callable[[int], list[tuple[float, np.ndarray]]] | None,
        bus: EventBus,
        playing: Callable[[], bool],
        *,
        lexicon: Lexicon | None = None,
    ):
        run_dir = config.paths.data_dir / "run"
        owner = config.owner.name
        prompts = PromptLibrary(config.paths.config_dir / "prompts", run_dir, owner)
        self.personality = Personality(config, memory)
        self.context = ContextAssembler(
            self.personality,
            memory.retriever,
            memory.embedder,
            memory.memories,
            memory.turns,
            tasks,
            memory.tasks,
            faces,
            memory.proposals,
            lexicon,
            prompts,
            config,
        )
        self.tools = JarvisTools(
            tasks,
            self.context,
            lambda: self.responder.origin,
            frames,
            memory.memories,
            memory.turns,
            memory.embedder,
            lexicon,
            lambda: self.responder.job_id,
        )
        narrator = config.narrator
        voice = VoiceTraits(
            memory.personality, self.personality.core, config.character.prompt["voice_items"]
        )
        self.narrator = ThinkingNarrator(
            gateway,
            narrator,
            AsideValidator(narrator.min_words, narrator.max_words, owner),
            voice.text,
            playing,
            prompts.file("narrator"),
            run_dir / "bridge",
            owner,
        )
        bridge = config.bridge
        self.bridge = (
            BridgeGenerator(
                gateway,
                bridge,
                BridgeValidator(bridge.max_words, bridge.social_max_words),
                voice.text,
                prompts.file("bridge"),
                run_dir / "bridge",
                owner,
            )
            if bridge.enabled
            else None
        )
        self.hearing = HearingNotes(bus, config.audio.unsure_confidence)
        self.responder = Responder(
            gateway,
            self.context,
            self.tools,
            ConversationSummarizer(gateway, prompts, config.responder.summary_budget_usd),
            self.narrator,
            self.bridge,
            self.hearing,
            config.responder,
            bus,
            run_dir / "responder",
            owner,
        )
        self._listening: asyncio.Task[None] | None = None

    async def start(self):
        """Starts hearing notes and opens the responder, narrator and bridge sessions."""
        self._listening = asyncio.create_task(self.hearing.run())
        await self.responder.start()
        self.narrator.start()
        if self.bridge is not None:
            await self.bridge.start()

    async def close(self):
        """Closes the bridge, the narrator and the responder; each closes when an earlier raises."""
        if self._listening is not None:
            self._listening.cancel()
            await asyncio.gather(self._listening, return_exceptions=True)
        try:
            if self.bridge is not None:
                await self.bridge.close()
        finally:
            try:
                await self.narrator.close()
            finally:
                await self.responder.close()
