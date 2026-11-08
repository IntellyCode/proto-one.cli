import asyncio
from collections.abc import Callable

import numpy as np

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.responder import Responder
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import FaceSourcePort, ListeningPort, TaskPort
from jarvis.lexicon import Lexicon
from jarvis.memory import MemoryStore
from jarvis.personality import Personality
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.voice import Voice
from jarvis.voice.aside_validator import AsideValidator
from jarvis.voice.voice_style import VoiceStyle


class Brain:
    """The mind and its Haiku voice: personality, context, tools and responder, wired.

    `responder` implements `ResponderPort`, with the `hearing` notes. `voice` words every clause
    and the responder streams complete sentences and thinking paragraphs through `mind`. The
    voice runs in `<data_dir>/run/voice` with `voice.md`. The voice reads its style from
    `VoiceStyle` and the `## Voice` section of `core.md`, and reads whether Jarvis is speaking
    from `playing`. `context.for_task` builds worker task prompts.
    The app passes the shared `Lexicon` as `lexicon`, which gives the responder its
    `lexicon_correct` tool and the session prompt its terms line; without it both are absent.
    `listening` gives the responder
    its `mute` tool and is the app's one `Listening` gate in voice mode. `frames` is the camera
    frame provider of the camera stage, which gives the responder its `look` tool.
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
        listening: ListeningPort | None = None,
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
            listening=listening,
        )
        style = VoiceStyle(
            memory.personality, self.personality.core, config.voice.style_items
        )
        validator = AsideValidator(config.voice.min_words, config.voice.max_words, owner)
        self.voice = Voice(
            gateway,
            config.voice,
            validator,
            style.text,
            playing,
            prompts.file("voice"),
            run_dir / "voice",
            owner,
            ConversationSummarizer(gateway, prompts, config.voice.summary_budget_usd),
        )
        self.hearing = HearingNotes(bus, config.audio.unsure_confidence)
        self.responder = Responder(
            gateway,
            self.context,
            self.tools,
            ConversationSummarizer(gateway, prompts, config.responder.summary_budget_usd),
            self.hearing,
            config.responder,
            bus,
            run_dir / "responder",
            owner,
            voice=self.voice,
        )
        self._listening: asyncio.Task[None] | None = None

    async def start(self):
        """Starts hearing notes and opens the responder and voice sessions."""
        self._listening = asyncio.create_task(self.hearing.run())
        await self.responder.start()
        await self.voice.start()

    async def close(self):
        """Closes the voice and the responder.

        Each closes when the earlier one raises.
        """
        if self._listening is not None:
            self._listening.cancel()
            await asyncio.gather(self._listening, return_exceptions=True)
        try:
            await self.voice.close()
        finally:
            await self.responder.close()
