import asyncio
import time
from collections.abc import Callable

import numpy as np

from jarvis.app.app_parts import AppParts
from jarvis.app.reload_trigger import ReloadTrigger
from jarvis.app.self_tools import SelfTools
from jarvis.app.shutdown_trigger import ShutdownTrigger
from jarvis.audio.listening import Listening
from jarvis.audio.name_gate import NameGate
from jarvis.audio.transcription import Transcription
from jarvis.brain import Brain
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.day_lines import DayLines
from jarvis.brain.memory_tools import MemoryTools
from jarvis.brain.owner_turn import OwnerTurn
from jarvis.brain.provenance import Provenance
from jarvis.character import Character
from jarvis.config import JarvisConfig
from jarvis.findings import FindingShelf
from jarvis.findings.finding_store import FindingStore
from jarvis.heartbeat.curiosity_tools import CuriosityTools
from jarvis.heartbeat.quiet_hours import QuietHours
from jarvis.heartbeat.reading_switch import ReadingSwitch
from jarvis.heartbeat.steers import Steers
from jarvis.intentions import Intentions
from jarvis.intentions.intention_store import IntentionStore
from jarvis.night import Night
from jarvis.places import PlaceBook
from jarvis.places.file_search_tools import FileSearchTools
from jarvis.places.place_store import PlaceStore
from jarvis.reflection import Reflector
from jarvis.reflection.calibration import Calibration
from jarvis.sessions import Sessions
from jarvis.turns.riders import Riders
from jarvis.vision import VisionService


class MindBuilder:
    """Builds the mind of a run: the brain, the reflection, the character and their tools.

    It sets the place book, the `Sessions` bridge when `sessions.enabled`, the intentions, the
    reload trigger, the reading switch, the steers,
    the shutdown trigger, the camera when vision runs, the voice-mode `Listening` gate, the
    finding shelf, the `Reflector`, the quiet hours, the night, the brain with
    every tool of the mind, the restore of the brain and the reflection from the saved state, and
    the `Character`.
    It reads the parts of `CoreBuilder` and `WorkerBuilder`; its wiring lambdas read the brain,
    the turn controller, the terminal UI and the speech parts at call time.
    """

    def __init__(self, config: JarvisConfig, voice: bool):
        self._config = config
        self._voice = voice

    def build(self, parts: AppParts):
        """Sets the mind's parts.

        Args:
            parts: The run's parts, with the parts of `CoreBuilder` and `WorkerBuilder` set.
        """
        config = self._config
        paths = config.paths
        memory = parts.memory
        parts.places = PlaceBook(
            PlaceStore(memory.database),
            memory.embedder,
            parts.bus,
            root=paths.wiki_dir,
            trusted=config.workers.trusted_folders,
            ago=lambda ts, now: parts.brain.personality.time.ago(ts, now),
        )
        parts.intentions = Intentions(
            memory.database,
            propose=lambda proposal: parts.controller.propose_speech(proposal),
            parse=lambda text: parts.brain.personality.time.parse(text),
            time_text=lambda ts: parts.brain.personality.time.local(ts).strftime(
                "%a %d %b %H:%M"
            ),
            conversation=lambda: parts.brain.responder.origin,
            delivered=lambda since: memory.proposals.delivered_refs(since),
        )
        parts.trigger = ReloadTrigger(
            lambda: parts.ui.wait_reload(), lambda: parts.ui.clear_reload()
        )
        parts.reading = ReadingSwitch(parts.bus)
        parts.steers = Steers(
            IntentionStore(memory.database),
            memory.kv,
            config.heartbeat.steer_half_life_days,
            config.heartbeat.steer_dry_reads,
        )
        parts.shutdown_trigger = ShutdownTrigger()
        owner_turn = OwnerTurn(memory.turns, parts.runs)

        async def owner() -> bool:
            return await owner_turn.holds(parts.brain.responder.origin[1])

        self_tools = SelfTools(
            parts.trigger,
            parts.shutdown_trigger,
            owner,
            lambda: parts.brain.responder.origin[1],
        )
        curiosity_tools = CuriosityTools(
            IntentionStore(memory.database),
            parts.reading,
            parts.steers,
            paths.wiki_dir,
            owner,
            conversation=lambda: parts.brain.responder.origin,
        )
        parts.sessions = (
            Sessions(
                config.sessions,
                parts.bus,
                asked=lambda: owner_turn.holds(parts.brain.responder.answering),
                confirm=lambda ts: owner_turn.confirmation(
                    ts, config.automation.confirm, config.automation.approval_s
                ),
                owner_label=parts.owner.label,
                window_s=config.automation.approval_s,
            )
            if config.sessions.enabled
            else None
        )
        session_tools = [] if parts.sessions is None else parts.sessions.tools
        session_read_tools = [] if parts.sessions is None else parts.sessions.read_tools
        parts.vision = (
            VisionService(config.vision, paths.models_dir, parts.bus)
            if config.vision.enabled
            else None
        )
        parts.listening = None
        parts.transcription = None
        if self._voice:

            def drop_listening_utterance() -> None:
                task = asyncio.get_running_loop().create_task(parts.controller.drop_utterance())
                parts.dropping.add(task)
                task.add_done_callback(parts.dropping.discard)

            parts.listening = Listening(
                config.listen,
                parts.bus,
                lambda: parts.speech_out.speaking(),
                lambda muted: parts.speech_in.set_user_muted(muted),
                drop_listening_utterance,
            )
            if config.automation.screen and parts.mac.typer is not None:
                parts.transcription = Transcription(
                    parts.bus,
                    lambda: parts.listening,
                    lambda: parts.speech_in,
                    parts.mac.typer.transcribe,
                    parts.mac.typer.copy,
                    lambda: parts.controller.flush_transcribed(),
                    NameGate(config.listen, parts.lexicon.name_matcher),
                    config.listen.transcribe_collect_s,
                    parts.owner.label,
                )
        parts.shelf = FindingShelf(
            FindingStore(memory.database),
            memory.embedder,
            memory.turns,
            config.findings.min_cosine,
            config.character.decay_half_life_days["interest"] * 86400,
            ago=parts.time_sense.ago,
        )
        parts.reflector = Reflector(
            config,
            parts.policy,
            parts.gateway,
            parts.bus,
            memory.thoughts,
            Calibration(
                memory.thoughts,
                memory.turns,
                memory.memories,
                config.reflection,
                parts.owner,
            ),
            parts.pool,
            parts.prompts,
            lambda: parts.brain.context.constitution(),
            lambda: parts.brain.context.reflection_blocks(),
            ConversationSummarizer(
                parts.gateway, parts.prompts, config.responder.summary_budget_usd
            ).summarize,
            lambda query, since, until: parts.brain.context.recall_deep(query, since, until),
            turns=memory.turns,
            speakers=parts.runs,
            owner=parts.owner,
            skills=parts.skills,
            last_step=parts.worker.last_step,
            extra=[
                *parts.places.tools(),
                *FileSearchTools(parts.file_search).tools,
                *session_read_tools,
            ],
            lines=[parts.intentions.lines],
            wait=parts.shelf.keep,
        )
        parts.quiet = QuietHours(config.heartbeat.quiet_start, config.heartbeat.quiet_end)
        provenance = Provenance(
            memory.retriever,
            memory.memories,
            memory.turns,
            memory.tasks,
            memory.persons,
            day_text=lambda ts: f"{parts.time_sense.local(ts):%a %d %b %Y}",
        )
        memory_tools = MemoryTools(
            memory.memories,
            memory.retriever,
            memory.turns,
            memory.persons,
            memory.embedder,
            provenance,
            parts.off_record,
            parts.bus,
            conversation=lambda: parts.brain.responder.origin,
            speakers=parts.runs,
        )
        parts.night = Night(
            memory.database,
            memory.tasks,
            memory.heartbeats,
            parts.pool.submit,
            parts.quiet,
            parts.time_sense,
            lambda: parts.brain.responder.origin,
        )
        day_lines = DayLines(
            memory.conversations,
            memory.memories,
            memory.tasks,
            parts.time_sense,
            parts.owner,
            parts.intentions.open,
            parts.night.ready,
        )
        parts.riders = Riders()
        parts.brain = Brain(
            config,
            parts.gateway,
            memory,
            parts.pool,
            parts.vision,
            _frames(parts.vision),
            parts.bus,
            parts.owner,
            policy=parts.policy,
            lexicon=parts.lexicon,
            listening=parts.listening,
            people=parts.people,
            speakers=parts.runs,
            thoughts=parts.reflector.thoughts,
            riders=parts.riders,
            skills=parts.skills,
            extra=[
                *parts.places.tools(),
                *FileSearchTools(parts.file_search).tools,
                *parts.intentions.tools(),
                *self_tools.tools,
                *session_tools,
                *curiosity_tools.tools,
                *memory_tools.tools,
                *parts.night.tools(),
                *parts.shelf.tools(),
                *parts.mac.tools.mind_tools(
                    owner, parts.pool.submit, lambda: parts.brain.responder.origin
                ),
                *parts.gate.tools(),
                *parts.show.mind_tools(),
                *([] if parts.transcription is None else parts.transcription.tools(owner)),
            ],
            places=parts.places.brief,
            day=day_lines.lines,
            waiting=parts.shelf.lines,
            off_record=lambda: parts.off_record.on,
        )
        if parts.resume is not None:
            parts.brain.restore(parts.resume.mind, parts.resume.conversation_id)
            parts.reflector.restore(parts.resume.reflection, parts.resume.conversation_id)
        parts.character = Character(
            memory,
            memory.turns,
            memory.memories,
            parts.gateway,
            parts.prompts,
            parts.brain.personality.core,
            parts.pool.escalate,
            parts.owner,
            config,
            time.time,
            wikis=parts.wikis.current,
        )


def _frames(
    vision: VisionService | None,
) -> Callable[[int], list[tuple[float, np.ndarray]]] | None:
    if vision is None:
        return None
    return lambda n: [(frame.ts, frame.rgb) for frame in vision.recent_frames(n)]
