import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, Any

import numpy as np
from claude_agent_sdk import SdkMcpTool

from jarvis.brain.context_assembler import ContextAssembler
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.hearing_notes import HearingNotes
from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.brain.owner_turn import OwnerTurn
from jarvis.brain.responder import Responder
from jarvis.brain.task_admission import TaskAdmission
from jarvis.brain.task_origin import TaskOrigin
from jarvis.brain.task_tools import TaskTools
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    FaceSourcePort,
    HandoverState,
    ListeningPort,
    PeoplePort,
    SignalLine,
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
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.signals.reply_reader import ReplyReader
from jarvis.turns.speaker_runs import SpeakerRuns
from jarvis.voice import Voice

if TYPE_CHECKING:
    from jarvis.owner_skills import OwnerSkills
    from jarvis.worker_types import WorkerTypes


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
    `look` tool. `policy` gives System 1's session its folder, its deny patterns and the settings
    file that carries them. `extra` tools are served beside the responder's own, and `places`
    returns the `[Context]` place lines of a worker task's brief. `day` and `waiting` give the
    turn context its first-turn `[Last time]`, `[Today]` and `[Briefing ready]` lines and its
    `[Background thought]` findings.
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
        policy: WorkerPolicy,
        lexicon: Lexicon | None = None,
        listening: ListeningPort | None = None,
        people: PeoplePort | None = None,
        speakers: SpeakerRuns | None = None,
        thoughts: ThoughtPort | None = None,
        extra: Sequence[SdkMcpTool[Any]] = (),
        places: Callable[[str], Awaitable[list[str]]] | None = None,
        day: Callable[[str, float], Awaitable[list[SignalLine]]] | None = None,
        waiting: Callable[[str, str], Awaitable[list[SignalLine]]] | None = None,
        off_record: Callable[[], bool] = lambda: False,
        worker_types: "WorkerTypes | None" = None,
        owner_skills: "OwnerSkills | None" = None,
    ):
        run_dir = config.paths.data_dir / "run"
        prompts = PromptLibrary(
            config.paths.config_dir / "prompts", run_dir, owner, config.listen.name
        )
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
            places=places,
            day=day,
            waiting=waiting,
            present=speakers.bands if speakers is not None else dict,
            worker_types=worker_types,
            owner_skills=owner_skills,
        )
        async def origin() -> TaskOrigin:
            conversation_id, turn_id = self.responder.origin
            return TaskOrigin(
                conversation_id=conversation_id,
                origin_turn_id=turn_id,
                requester_turn_id=turn_id,
            )

        task_tools = TaskTools(
            tasks,
            TaskAdmission(
                root=config.paths.wiki_dir,
                trusted=policy.trusted(),
                auto=config.claude.permissions == "auto",
            ),
            OwnerTurn(memory.turns, speakers),
            origin,
            "quick",
            owner_label=owner.label,
            types=worker_types,
            skills=owner_skills,
            screen=config.automation.screen,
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
            task_tools=task_tools,
            speakers=speakers,
            extra=extra,
            off_record=off_record,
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
            [config.paths.wiki_dir],
            policy.deny(),
            policy.write("read", writes=False),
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
