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
    ThoughtPort,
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


class Brain:
    """System 1: personality, context, tools, responder and voice, wired.

    `responder` implements `ResponderPort`, with the `hearing` notes, and writes the words the
    room hears; `voice` reads its answer sentences into spoken clauses through one `ReplyReader`.
    `context.for_task` builds worker task prompts. `owner` is the app's `OwnerName`, loaded
    before the brain is built. The app passes the shared `Lexicon` as `lexicon`, which gives the
    responder its `lexicon_correct` tool and the session prompt its terms line; without it both
    are absent. `listening` gives the responder its `mute` tool, gives the turn context its
    woken-by-name line, and is the app's one `Listening` gate in voice mode. `people` gives the
    responder its `introduce` and `forget_person` tools, and `speakers`, the `SpeakerRuns` the
    turn controller fills, gives the responder each turn's speakers and the people present.
    `thoughts` is System 2's `ThoughtPort`; the turn context carries the thoughts it holds and
    the responder reports the fate of each query's thoughts.
    `frames` is the camera frame provider of the camera stage, which gives the responder its
    `look` tool.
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
        owner: OwnerName,
        *,
        lexicon: Lexicon | None = None,
        listening: ListeningPort | None = None,
        people: PeoplePort | None = None,
        speakers: SpeakerRuns | None = None,
        thoughts: ThoughtPort | None = None,
    ):
        run_dir = config.paths.data_dir / "run"
        prompts = PromptLibrary(config.paths.config_dir / "prompts", run_dir, owner)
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
            thoughts,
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
            lambda name, args, result: self.responder.record_action(name, args, result),
            listening=listening,
            people=people,
        )
        self.voice = Voice(ReplyReader())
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
            thoughts=thoughts,
        )
        self._listening: asyncio.Task[None] | None = None

    async def start(self) -> SystemPhase:
        """Starts hearing notes and opens the responder session.

        Returns:
            The responder's phase, as `Responder.start`.
        """
        self._listening = asyncio.create_task(self.hearing.run())
        return await self.responder.start()

    def snapshot(self) -> HandoverState:
        """Returns the history of the responder."""
        return self.responder.snapshot()

    def restore(self, state: HandoverState, conversation_id: str):
        """Sets the history of the responder and its conversation, before `start`."""
        self.responder.restore(state, conversation_id)

    async def close(self):
        """Stops the hearing notes and closes the responder."""
        if self._listening is not None:
            self._listening.cancel()
            await asyncio.gather(self._listening, return_exceptions=True)
        await self.responder.close()
