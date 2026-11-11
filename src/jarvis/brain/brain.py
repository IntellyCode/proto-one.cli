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
from jarvis.contracts import (
    FaceSourcePort,
    HandoverState,
    ListeningPort,
    PeoplePort,
    SystemPhase,
    TaskPort,
    TurnRecorded,
)
from jarvis.lexicon import Lexicon
from jarvis.memory import MemoryStore
from jarvis.people.owner_name import OwnerName
from jarvis.personality import Personality
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.signals.reply_reader import ReplyReader
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.voice import Voice
from jarvis.voice.voice_style import VoiceStyle


class Brain:
    """The mind and its Haiku voice: personality, context, tools and responder, wired.

    `responder` implements `ResponderPort`, with the `hearing` notes. `voice` words every clause
    and the responder streams complete sentences and thinking paragraphs through `mind`. The
    voice runs in `<data_dir>/run/voice` with `voice.md`. The voice reads its style from
    `VoiceStyle` and the `## Voice` section of `core.md`, and reads whether Jarvis is speaking
    from `playing`. The voice drafts its first line at each pause on its own session, and one
    `ReplyReader` reads the replies. `context.for_task` builds worker task prompts.
    `owner` is the app's `OwnerName`, loaded before the brain is built. The voice prompt is
    rendered at construction and again after the recorded turn that follows a change of the
    owner's label, and each new voice session reads the file as it stands.
    The app passes the shared `Lexicon` as `lexicon`, which gives the responder its
    `lexicon_correct` tool and the session prompt its terms line; without it both are absent.
    `listening` gives the responder
    its `mute` tool, gives the turn context its woken-by-name line, and is the app's one
    `Listening` gate in voice mode. `people` gives the
    responder its `introduce` and `forget_person` tools, and `speakers`, the `SpeakerRuns` the
    turn controller fills, gives the mind each turn's speakers and the people present. `frames`
    is the camera frame provider of the camera stage, which gives the responder its `look` tool.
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
        owner: OwnerName,
        *,
        lexicon: Lexicon | None = None,
        listening: ListeningPort | None = None,
        people: PeoplePort | None = None,
        speakers: SpeakerRuns | None = None,
    ):
        run_dir = config.paths.data_dir / "run"
        self._bus = bus
        self._owner = owner
        prompts = PromptLibrary(config.paths.config_dir / "prompts", run_dir, owner)
        self._prompts = prompts
        voice_prompt = prompts.file("voice")
        self._voice_label = owner.label
        self.personality = Personality(config, memory, owner)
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
            memory.persons,
            owner,
            config,
            listening,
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
            people=people,
        )
        style = VoiceStyle(
            memory.personality, self.personality.core, config.voice.style_items
        )
        reader = ReplyReader()
        self.voice = Voice(
            gateway,
            config.voice,
            reader,
            style.text,
            playing,
            voice_prompt,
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
            speakers=speakers,
        )
        self._listening: asyncio.Task[None] | None = None
        self._rendering: asyncio.Task[None] | None = None

    async def start(self) -> SystemPhase:
        """Starts hearing notes and the voice prompt renderer, and opens the responder session.

        `voice.start` opens the voice.

        Returns:
            The responder's phase, as `Responder.start`.
        """
        self._listening = asyncio.create_task(self.hearing.run())
        self._rendering = asyncio.create_task(self._render_voice_prompt())
        return await self.responder.start()

    def snapshot(self) -> tuple[HandoverState, HandoverState]:
        """Returns the histories of the responder and the voice."""
        return self.responder.snapshot(), self.voice.snapshot()

    def restore(self, mind: HandoverState, voice: HandoverState):
        """Sets the histories of the responder and the voice, before `start`."""
        self.responder.restore(mind)
        self.voice.restore(voice)

    async def close(self):
        """Closes the voice and the responder.

        Each closes when the earlier one raises.
        """
        tasks = [task for task in (self._listening, self._rendering) if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        try:
            await self.voice.close()
        finally:
            await self.responder.close()

    async def _render_voice_prompt(self):
        subscription = self._bus.subscribe(TurnRecorded)
        try:
            async for _ in subscription:
                if self._owner.label != self._voice_label:
                    self._voice_label = self._owner.label
                    self._prompts.file("voice")
        finally:
            subscription.close()
