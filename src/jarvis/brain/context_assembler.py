import re
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING

from jarvis.brain.body_facts import BodyFacts
from jarvis.brain.core_layers import CoreLayers
from jarvis.brain.relevance_floor import RelevanceFloor
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.task_context import TaskContext
from jarvis.brain.turn_context import TurnContext
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    Channel,
    ConversationRecord,
    FaceSourcePort,
    Heard,
    IdentityBand,
    ListeningPort,
    RecalledItem,
    SignalLine,
    SignalTag,
    SpeechProposal,
    TaskPort,
    TaskRequest,
    Thought,
    ThoughtPort,
    TurnRecord,
    WorkerTaskRecord,
)
from jarvis.lexicon import Lexicon
from jarvis.memory.embedder import Embedder
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.memory.proposal_store import ProposalStore
from jarvis.memory.retriever import RECALL_HEADER, Retriever
from jarvis.memory.task_store import TaskStore
from jarvis.memory.transcript_renderer import TranscriptRenderer
from jarvis.memory.turn_log import TurnLog
from jarvis.people.owner_name import OwnerName
from jarvis.personality import Personality
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.signals.thought_lines import background_thought, second_thought

if TYPE_CHECKING:
    from jarvis.owner_skills import OwnerSkills
    from jarvis.worker_types import WorkerTypes

FINISHED_WINDOW_S = 86_400
OPEN_TASK_STATES = frozenset({"queued", "running", "waiting"})
UNTOLD_ITEMS = 10
GUEST = re.compile(r"Guest (\d+)")
UNKNOWN_OWNER = "The owner's name is unknown."
WOKEN_BY_NAME = "Your name just woke you."
RENDERER = SignalRenderer()


class ContextAssembler:
    """The prompts Claude reads about the owner, Jarvis and the moment, per session, turn and task.

    Every per-turn and per-task text is paradigm lines written through `SignalRenderer`. Budgets
    count 4 characters per token. Prompt files go to `<data_dir>/run/responder/` and
    `<data_dir>/run/worker/`; role prompts come from the prompt library. `lexicon` supplies the
    terms line of the session prompt, which is left out without it. `persons` names the speakers
    of stored turns. Every session prompt takes its enclave, learned core and memory map from one
    `CoreLayers`. `thoughts` is System 2's port: each turn context reads the thoughts queued for the
    conversation, and a context built without it carries none. `places` returns the rendered
    `[Context]` place lines of a worker task's brief. `day` returns the `[Last time]`, `[Today]`
    and `[Briefing ready]` lines of a conversation's first turn, and `waiting` the
    `[Background thought]` lines of findings close to a turn's words. `present` returns the bands
    of the turn's speakers, which the recall's privacy rule reads. `worker_types` adds the
    `## My worker types` section to every session prompt and a task's type section to its worker
    prompt. `owner_skills` adds the `## My skills` section after it and a task's skills section
    to its worker prompt.
    """

    def __init__(
        self,
        personality: Personality,
        retriever: Retriever,
        embedder: Embedder,
        memories: MemoryRepository,
        turns: TurnLog,
        tasks: TaskPort,
        task_records: TaskStore,
        faces: FaceSourcePort | None,
        proposals: ProposalStore,
        lexicon: Lexicon | None,
        prompts: PromptLibrary,
        persons: PersonStore,
        owner: OwnerName,
        config: JarvisConfig,
        listening: ListeningPort | None = None,
        thoughts: ThoughtPort | None = None,
        places: Callable[[str], Awaitable[list[str]]] | None = None,
        day: Callable[[str, float], Awaitable[list[SignalLine]]] | None = None,
        waiting: Callable[[str, str], Awaitable[list[SignalLine]]] | None = None,
        *,
        present: Callable[[], dict[str, IdentityBand]],
        worker_types: "WorkerTypes | None" = None,
        owner_skills: "OwnerSkills | None" = None,
    ):
        self._worker_types = worker_types
        self._owner_skills = owner_skills
        self._listening = listening
        self._thoughts = thoughts
        self._places = places
        self._day = day
        self._waiting = waiting
        self._present = present
        self._persons = persons
        self._transcripts = TranscriptRenderer(owner)
        self._personality = personality
        self._retriever = retriever
        self._floor = RelevanceFloor(embedder, memories, config.memory.past_min_cosine)
        self._body = BodyFacts(config)
        self._screen = config.automation.screen
        self._memories = memories
        self._turns = turns
        self._tasks = tasks
        self._task_records = task_records
        self._faces = faces
        self._proposals = proposals
        self._lexicon = lexicon
        self._prompts = prompts
        self._owner = owner
        self._run_dir = config.paths.data_dir / "run"
        self._root = config.paths.wiki_dir
        self._turn_chars = 4 * config.responder.context_budget_tokens
        self._recall_k = config.memory.recall_k
        self._recall_tokens = config.memory.recall_budget_tokens
        self._recall_guard = config.memory.recall_guard_items
        self._gists_k = config.memory.gists_per_turn
        self._terms_tokens = config.lexicon.terms_line_tokens
        self._layers = CoreLayers(personality, memories, config.character.constitution_sections)
        self._said: tuple[str, dict[str, SignalLine]] = ("", {})

    def _bands(self, channel: Channel | None) -> dict[str, IdentityBand]:
        """Returns the bands recall reads.

        A typed turn reads the owner at `known`; every other turn reads the live speakers' bands.

        Args:
            channel: The channel of the turn the recall belongs to.

        Returns:
            The bands keyed by person id.
        """
        return {OWNER: "known"} if channel == "text" else self._present()

    async def for_turn(
        self,
        conversation_id: str,
        text: str,
        channel: Channel,
        before: float,
        exclude: set[str],
        session: SessionPrompt | None,
    ) -> TurnContext:
        """Returns the paradigm lines of context of the responder turn answering `text`.

        The lines come in this order. `[Said aloud]`: the spoken words of each earlier assistant
        turn the session lacks, one line per turn: a turn that started after the session's
        `opened_ts` and stays outside its `said` ids; a turn without `session` sends every
        earlier assistant turn. `[Context]`: the time block, then on the first turn the `day`
        lines, then the human state of a face source that has one. `[Task]`: one line per queued
        or running task System 1 started, per open finished task and per held result, or
        "nothing running"; the tasks of this conversation System 1 started
        that finished in the last 24 hours and whose session closed, each with its id, and the
        finished tasks of the recalled episodes; the
        proactive assistant
        turns since the last responder turn, as delivered; the expired undelivered proposals, of
        the latest 10 distinct lines, that pass the relevance floor against `text`, as still to
        tell, each line once.
        `[Context]`: the previous assistant turn's words when it was interrupted.
        `[Second thought]`: one line per queued second thought of the conversation, oldest
        first. `[Background thought]`: the queued side notes of the conversation merged into one
        line. Reading the queue through `ThoughtPort.take` hands the thoughts to this turn; the
        `waiting` lines follow the thoughts on every turn. `[Memory]`: the recalled items
        outside `exclude` that pass the relevance floor, at most
        `memory.recall_guard_items` within the turn's token budget, the gist slot outside
        `exclude`. `[Style]`: the traits close in meaning to the text and, on every refresh
        turn, the refresh lines. At the token budget the lowest-scored memories go first, then
        the second gist, then the refresh lines. A turn of channel
        `text` recalls shared memories and the owner's private memories.

        Args:
            conversation_id: The conversation of the turn.
            text: What the speaker said.
            channel: The channel it was said on.
            before: The turn's start; the turns of the conversation before it are its past.
            exclude: The memory and trait ids the session already holds, in its prompt and its
                earlier turns.
            session: The prompt of the session the turn goes to.

        Returns:
            The context lines, the memory and trait ids they inject and the assistant turn ids
            of their `[Said aloud]` lines.
        """
        now = time.time()
        earlier = [
            record
            for record in await self._turns.conversation(conversation_id)
            if record.t_start < before
        ]
        conversation = ConversationRecord(
            conversation_id=conversation_id,
            started_ts=earlier[0].t_start if earlier else before,
            ended_ts=None,
            n_turns=len(earlier) + 1,
            ingested_ts=None,
            captured_ts=None,
        )
        recalled = await self._retriever.recall(
            text,
            conversation_id,
            self._recall_guard,
            self._turn_chars // 4,
            present=self._bands(channel),
            turn_text=text,
            exclude=exclude,
            typed=channel == "text",
        )
        items = await self._floor.keep(recalled, {record.turn_id for record in earlier})
        bullets = [
            (self._item_line(item, now), item.ref if item.source == "memory" else None)
            for item in items
        ]
        lacking = [
            record
            for record in earlier
            if record.speaker == "assistant"
            and (
                session is None
                or (record.t_start >= session.opened_ts and record.turn_id not in session.said)
            )
        ]
        fixed = self._said_aloud(conversation_id, lacking)
        fixed.append(_line("Context", await self._personality.time.block(now, conversation)))
        if not earlier and self._day is not None:
            fixed += await self._day(conversation_id, now)
        state = None if self._faces is None else self._faces.latest_state()
        if state is not None:
            fixed.append(_line("Context", state.description))
        held = await self._task_records.held()
        fixed += [_line("Task", task) for task in self.tasks(now, held) or ["nothing running"]]
        finished = await self._finished(now, conversation_id, [ref for _, ref in bullets if ref])
        fixed += [_line("Task", line) for line in finished]
        fixed += [_line("Task", f"delivered: {line}") for line in _delivered(earlier)]
        fixed += [
            _line("Task", f"still to tell {self._owner.label}: {thing}")
            for thing in await self._untold(text, now)
        ]
        replies = [record for record in earlier if record.speaker == "assistant"]
        if replies and replies[-1].was_interrupted and replies[-1].text:
            fixed.append(_line("Context", _interruption(replies[-1])))
        thought_lines, taken = self._take_thoughts(conversation_id)
        fixed += thought_lines
        if self._waiting is not None:
            fixed += await self._waiting(text, conversation_id)
        gists = await self._gists(text, now, exclude, channel)
        index = 1 + sum(record.speaker == "user" for record in earlier)
        character = await self._personality.character.for_turn(text, exclude, index)
        traits = [
            (_line("Style", line.removeprefix("- ")), ref)
            for line, ref in zip(character.text.splitlines(), character.ids, strict=True)
        ]
        parts = (fixed, bullets, gists, traits)
        while len(_context(*parts)) > self._turn_chars and bullets:
            bullets.pop()
        while len(_context(*parts)) > self._turn_chars and len(gists) > 1:
            gists.pop()
        while len(_context(*parts)) > self._turn_chars and traits and traits[-1][1] in exclude:
            traits.pop()
        return TurnContext(
            text=_context(*parts),
            injected_ids=[
                ref for _, ref in [*bullets, *gists, *traits] if ref is not None
            ]
            + [thought.thought_id for thought in taken],
            thoughts=taken,
            said_ids=[record.turn_id for record in lacking],
        )

    def thoughts(self, conversation_id: str) -> TurnContext:
        """Returns the thought lines of the conversation's queued thoughts as a turn context."""
        lines, taken = self._take_thoughts(conversation_id)
        return TurnContext(
            text=RENDERER.render(lines),
            injected_ids=[thought.thought_id for thought in taken],
            thoughts=taken,
        )

    def speakers(self, turn: TurnRecord, heard: Heard | None, present: list[str]) -> list[str]:
        """Returns the `[Context]` lines of who spoke the turn and who is present.

        The lines name the channel, "The owner's name is unknown." while it is, "Your name just
        woke you." while the listening gate reports a wake by name, the people `present`, each
        change of speaker within `heard`, and the identity band of each speaker of `heard` at its
        first run, in order of first speech.
        """
        channel = "spoken" if turn.channel == "voice" else "typed"
        lines = [_line("Context", f"Channel: {channel}.")]
        if self._owner.name is None:
            lines.append(_line("Context", UNKNOWN_OWNER))
        if self._listening is not None and self._listening.woken_by_name:
            lines.append(_line("Context", WOKEN_BY_NAME))
        if present:
            lines.append(_line("Context", f"Present: {', '.join(present)}."))
        if heard is not None:
            runs = heard.runs
            lines += [
                _line("Context", f"Speaker changed from {a.display} to {b.display}.")
                for a, b in zip(runs, runs[1:], strict=False)
            ]
            bands: dict[str, IdentityBand] = {}
            for run in runs:
                bands.setdefault(run.display, run.band)
            identity = ", ".join(f"{name} {band}" for name, band in bands.items())
            lines.append(_line("Context", f"Identity: {identity}."))
        return [RENDERER.render([line]) for line in lines]

    def speech(self, turn: TurnRecord, heard: Heard | None) -> list[str]:
        """Returns the turn's speech lines, one per run of `heard`.

        A typed run, and a typed turn without `heard`, reads `[Typed]`, a run of a guest without
        a name `[Guest N]`, every other run `[Person: name]`. A spoken turn without `heard` is
        the owner's words.
        """
        if heard is not None:
            lines = [
                SignalLine(tag="Typed", label=None, text=run.text)
                if run.typed
                else _speech(run.display, run.text)
                for run in heard.runs
            ]
        elif turn.channel == "text":
            lines = [SignalLine(tag="Typed", label=None, text=turn.text)]
        else:
            lines = [SignalLine(tag="Person", label=self._owner.label, text=turn.text)]
        return [RENDERER.render([line]) for line in lines]

    def _said_aloud(self, conversation_id: str, replies: list[TurnRecord]) -> list[SignalLine]:
        """Returns the spoken words of each assistant turn of `replies`, one line per turn.

        Each turn's line is built once per conversation and held by turn id; a turn of another
        conversation starts a new set of lines.
        """
        if self._said[0] != conversation_id:
            self._said = (conversation_id, {})
        lines = self._said[1]
        for turn in replies:
            if turn.turn_id not in lines:
                words = " ".join(part for part in (turn.bridge_text, turn.text) if part)
                lines[turn.turn_id] = _line("Said aloud", words)
        return [lines[turn.turn_id] for turn in replies]

    async def session_prompt(
        self, job_id: str, summary: str | None, carried: list[str]
    ) -> SessionPrompt:
        """Writes the system prompt of the responder session `job_id` and returns it.

        The file holds, in order: the constitution sections of `core.md` byte for byte,
        `responder.md`, "## Who I am now", "## My body" and "## Where I live" from the running
        config, the `## My worker types` section with `worker_types`, the `## My skills` section
        with `owner_skills`, one `[Core]` line per core
        memory in rank order, one `[Index]` line per topic of the `MemoryIndex`, the terms line,
        and, for a session that continues a conversation, "## This conversation so far" with
        `summary` and the `carried` lines word for word. A
        core rule reads as its self-model line, every other core memory as
        `<id> | <kind> | <text>`. With `automation.screen` on, the screen paragraph of
        `responder_screen.md` follows the responder prompt.

        Args:
            job_id: The job id of the session, the name of the file.
            summary: The summary of the conversation before `carried`, if any.
            carried: The most recent lines of the conversation, one speaker line each.

        Returns:
            The file and the memory and trait ids it injects.
        """
        parts = [self.constitution(), self._prompts.text("responder").strip()]
        if self._screen:
            parts.append(self._prompts.text("responder_screen").strip())
        ids = []
        character = await self._personality.character.for_session()
        if character.ids:
            parts.append(f"## Who I am now\n{character.text}")
            ids += character.ids
        parts += [self._body.body(), self._body.home()]
        if self._worker_types is not None:
            parts.append(self._worker_types.menu())
        if self._owner_skills is not None:
            parts.append(self._owner_skills.menu())
        memory_parts, memory_ids = await self._layers.learned("mind")
        parts += memory_parts
        ids += memory_ids
        if self._lexicon is not None and (line := self._lexicon.terms_line(self._terms_tokens)):
            parts.append(line)
        path = self._run_dir / "responder" / f"{job_id}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "\n\n".join(parts) + "\n"
        if summary is not None or carried:
            text += "\n" + self._conversation(summary, carried)
        path.write_text(text)
        return SessionPrompt(path=path, injected_ids=ids, opened_ts=time.time())

    def constitution(self) -> str:
        """Returns the constitution sections of `core.md` byte for byte."""
        return self._layers.enclave()

    async def reflection_blocks(self) -> list[str]:
        """Returns System 2's learned part: the `[Core]` lines of the learned principles."""
        return (await self._layers.learned("reflection"))[0]

    async def for_task(self, request: TaskRequest) -> TaskContext:
        """Writes the system prompt of a worker task and returns it with the task's user prompt.

        The system prompt holds the enclave, `worker.md`, the section of the task's worker type
        when it names an active one, the skills section of `owner_skills`, "## Where I live", the
        learned core and the memory map of `CoreLayers`, the principles scoped `wiki_fact` or
        `wiki_summary` outside the core,
        and the time block. The user prompt is paradigm lines: the owner's words as the
        first `[Intent]` when the request carries them, the task as the next `[Intent]`,
        what done looks like as the `[Intent]` after it when the request carries it, the
        folder and write scope as `[Context]`, the stay line of a persistent request after it,
        the places the `places` source returns for
        the question after that line, the last 6 turns of its conversation as speech and
        `[Said aloud]` lines, and the memories recalled for it outside the core and the
        scoped principles as `[Memory]` lines after the recall header as `[Context]`. The
        context records the bands of the turn that started the task, which its recall and
        the worker's `recall_deep` read.
        """
        now = time.time()
        learned, core_ids = await self._layers.learned("worker")
        block = await self._personality.self_model.for_scope(
            ["wiki_fact", "wiki_summary"], set(core_ids)
        )
        system = [self._layers.enclave(), self._prompts.text("worker").strip()]
        if self._worker_types is not None and request.worker_type is not None:
            if section := self._worker_types.section(request.worker_type):
                system.append(section)
        if self._owner_skills is not None:
            system.append(self._owner_skills.section(request.skills))
        system += [self._body.home(), *learned]
        if block.ids:
            system.append(f"## Your principles for wiki answers\n{block.text}")
        system.append(f"## Time\n{await self._personality.time.block(now, None)}")
        path = self._run_dir / "worker" / f"{request.task_id}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n\n".join(system) + "\n")
        prompt: list[str] = []
        if request.said:
            prompt.append(
                RENDERER.render(
                    [_line("Intent", f"{self._owner.label} said: {request.said}")]
                )
            )
        prompt.append(RENDERER.render([_line("Intent", request.question)]))
        if request.done_when:
            prompt.append(
                RENDERER.render([_line("Intent", f"Done when: {request.done_when}")])
            )
        prompt.append(self._work_line(request))
        if request.persistent:
            prompt.append(self._stay_line())
        if self._places is not None and (places := await self._places(request.question)):
            prompt.append("\n".join(places))
        if request.conversation_id is not None:
            turns = (await self._turns.conversation(request.conversation_id))[-6:]
            persons = await self._persons.persons()
            prompt.append(self._transcripts.render(turns, with_ids=False, persons=persons))
        turn = await self._turns.get(request.origin_turn_id) if request.origin_turn_id else None
        present = self._bands(turn.channel if turn else None)
        items = await self._retriever.recall(
            request.question,
            request.conversation_id,
            self._recall_k,
            self._recall_tokens,
            present=present,
            turn_text=request.question,
            exclude={*core_ids, *block.ids},
        )
        if items:
            header = _line("Context", RECALL_HEADER)
            prompt.append(RENDERER.render([header, *(self._item_line(i, now) for i in items)]))
        return TaskContext(
            system_prompt_path=path,
            prompt="\n\n".join(prompt),
            injected_ids=core_ids
            + block.ids
            + [item.ref for item in items if item.source == "memory"],
            present=present,
        )

    def _work_line(self, request: TaskRequest) -> str:
        """Returns the `[Context]` line naming the folder the task works in and its write scope."""
        folder = request.cwd or str(self._root)
        if request.writes:
            text = f"Work in {folder}. You may write in: {', '.join(request.writes)}."
        else:
            text = f"Work in {folder}. This task reads only."
        return RENDERER.render([_line("Context", text)])

    def _stay_line(self) -> str:
        """Returns the `[Context]` line that keeps a companion with the owner across answers."""
        text = (
            f"You stay with {self._owner.label} through this work: after each answer you wait "
            "for his next words. Answer with `speech` alone unless he asks for detail."
        )
        return RENDERER.render([_line("Context", text)])

    async def recall_deep(
        self,
        query: str,
        since: str | None,
        until: str | None,
        *,
        present: dict[str, IdentityBand] | None = None,
        turn_text: str = "",
    ) -> str:
        """Returns the deep-recall `[Memory]` lines for `query`: memories and past turns.

        The lines cover active and archived memories and past turns. `since` and `until`
        are ISO 8601 dates or date-times in local time that bound the creation time when
        set. `present` and `turn_text` feed the privacy rule: a private memory joins when
        its subject is present at band `known` or `assumed`, or is named in `turn_text`;
        with neither, the lines hold shared memories and past turns.
        """
        now = time.time()
        parse = self._personality.time.parse
        items = await self._retriever.recall_deep(
            query,
            None if since is None else parse(since),
            None if until is None else parse(until),
            present=present,
            turn_text=turn_text,
        )
        if not items:
            return "The search of saved memories and past turns came back empty."
        return RENDERER.render([self._item_line(item, now) for item in items])

    def tasks(self, now: float, held: Sequence[WorkerTaskRecord] = ()) -> list[str]:
        """Returns one line per running task, companion, open finished task and held result.

        Each line belongs to a task System 1 started. A running line holds the id, status, age,
        effort and question. A companion's line reads
        `<id> | with you, <status> | <duration> old | <model> | <question>`, its model the
        record's or "default". An open finished task, whose session stays open, reads
        `<id> | open, ready for follow-ups | answered <ago> | <question>`. A held line reads
        `<id> finished, held until <owner> asks: <question>`.
        """
        lines = [
            f"{record.task_id} | {record.status} | "
            f"{self._personality.time.duration(now - record.created_ts)} old | "
            f"effort {record.effort} | {record.question}"
            for record in self._tasks.running()
            if record.started_by == "quick" and not record.persistent
        ]
        lines += [
            f"{record.task_id} | with you, {record.status} | "
            f"{self._personality.time.duration(now - record.created_ts)} old | "
            f"{record.model or 'default'} | {record.question}"
            for record in self._tasks.companions()
            if record.started_by == "quick"
        ]
        lines += [
            f"{record.task_id} | open, ready for follow-ups | answered "
            f"{self._personality.time.ago(record.finished_ts or record.created_ts, now)} | "
            f"{record.question}"
            for record in self._tasks.open_finished()
            if record.started_by == "quick" and not record.held
        ]
        lines += [
            f"{record.task_id} finished, held until {self._owner.label} asks: {record.question}"
            for record in held
            if record.started_by == "quick"
        ]
        return lines

    def _take_thoughts(self, conversation_id: str) -> tuple[list[SignalLine], list[Thought]]:
        """Takes the conversation's queued thoughts and returns their lines and the thoughts."""
        if self._thoughts is None:
            return [], []
        taken = self._thoughts.take(conversation_id)
        lines = [second_thought(thought) for thought in taken if thought.level == "second"]
        background = [thought for thought in taken if thought.level == "background"]
        if background:
            lines.append(background_thought(background))
        return lines, taken

    async def _finished(
        self, now: float, conversation_id: str, recalled: list[str]
    ) -> list[str]:
        lines = []
        seen = {record.task_id for record in self._tasks.open_finished()}
        for record in await self._task_records.finished_since(now - FINISHED_WINDOW_S):
            if (
                record.task_id in seen
                or record.conversation_id != conversation_id
                or record.status in OPEN_TASK_STATES
                or record.started_by != "quick"
                or record.held
            ):
                continue
            lines.append(self._finished_line(record, now))
            seen.add(record.task_id)
        episodes = [
            memory for memory in await self._memories.get(recalled) if memory.kind == "episode"
        ]
        for episode in episodes:
            for task_id in episode.attrs.get("task_ids", []):
                record = await self._task_records.get(task_id)
                if (
                    task_id in seen
                    or record is None
                    or record.status in OPEN_TASK_STATES
                    or record.started_by != "quick"
                    or record.held
                ):
                    continue
                seen.add(task_id)
                lines.append(self._finished_line(record, now))
        return lines

    def _finished_line(self, record: WorkerTaskRecord, now: float) -> str:
        outcome = "answer delivered" if record.status == "done" else record.status
        question = " ".join(record.question.split()[:12])
        when = record.created_ts if record.finished_ts is None else record.finished_ts
        return (
            f"{record.task_id} finished {self._personality.time.ago(when, now)}, "
            f"{outcome}: {question}"
        )

    async def _untold(self, text: str, now: float) -> list[str]:
        things = list(
            dict.fromkeys(
                " ".join(proposal.injection.lines)
                for proposal in await self._proposals.pending()
                if proposal.expires_ts <= now and not _approval(proposal)
            )
        )[-UNTOLD_ITEMS:]
        return await self._floor.matching(things, text)

    async def _gists(
        self, query: str, now: float, exclude: set[str], channel: Channel
    ) -> list[tuple[SignalLine, str | None]]:
        items = await self._retriever.gists(
            query,
            self._gists_k,
            present=self._bands(channel),
            turn_text=query,
            exclude=exclude,
            typed=channel == "text",
        )
        titles = {
            memory.id: memory.attrs["title"]
            for memory in await self._memories.get([item.ref for item in items])
        }
        return [
            (
                _line(
                    "Memory",
                    f"{item.ref} | gist | {titles[item.ref]} | read "
                    f"{self._personality.time.ago(item.created_ts, now)} | {item.text}",
                ),
                item.ref,
            )
            for item in items
        ]

    def _conversation(self, summary: str | None, carried: list[str]) -> str:
        lines = [
            "## This conversation so far",
            "You are in the middle of a conversation; the next message continues it.",
        ]
        if summary is not None:
            lines += ["Earlier, in summary:", summary]
        if carried:
            lines += ["Most recently, word for word:", *carried]
        return "\n".join(lines) + "\n"

    def _item_line(self, item: RecalledItem, now: float) -> SignalLine:
        return _line(
            "Memory",
            f"{item.ref} | {item.kind} | {self._personality.time.ago(item.created_ts, now)} | "
            f"confidence {item.confidence:.2f} | {item.text}",
        )


def _line(tag: SignalTag, text: str) -> SignalLine:
    return SignalLine(tag=tag, label=None, text=text)


def _interruption(reply: TurnRecord) -> str:
    """Returns the note on the interrupted `reply`: what was heard and what stayed unsaid."""
    note = f'Your previous answer was interrupted; what was heard: "{reply.text}"'
    unsaid = " ".join((reply.raw_text or "").split()[len(reply.text.split()) :])
    return f'{note}; still unsaid: "{unsaid}"' if unsaid else note


def _speech(display: str, text: str) -> SignalLine:
    """Returns the speech line of `text` said by the speaker labelled `display`."""
    if guest := GUEST.fullmatch(display):
        return SignalLine(tag="Guest", label=guest[1], text=text)
    return SignalLine(tag="Person", label=display, text=text)


def _context(
    fixed: list[SignalLine],
    bullets: list[tuple[SignalLine, str | None]],
    gists: list[tuple[SignalLine, str | None]],
    traits: list[tuple[SignalLine, str]],
) -> str:
    tagged = [line for group in (bullets, gists, traits) for line, _ in group]
    return RENDERER.render([*fixed, *tagged])


def _delivered(turns: list[TurnRecord]) -> list[str]:
    delivered: list[str] = []
    for record in turns:
        if record.speaker == "assistant":
            delivered = [*delivered, record.text] if record.end_of_turn_mode == "proactive" else []
    return delivered


def _approval(proposal: SpeechProposal) -> bool:
    """Returns whether `proposal` carries a gate approval line."""
    return proposal.source == "question" and any(
        line.startswith("[Approval ") for line in proposal.injection.lines
    )
