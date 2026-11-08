import time

from jarvis.brain.body_facts import BodyFacts
from jarvis.brain.relevance_floor import RelevanceFloor
from jarvis.brain.session_prompt import SessionPrompt
from jarvis.brain.task_context import TaskContext
from jarvis.brain.turn_context import TurnContext
from jarvis.config import JarvisConfig
from jarvis.contracts import (
    Channel,
    ConversationRecord,
    FaceSourcePort,
    RecalledItem,
    TaskPort,
    TaskRequest,
    TurnRecord,
    WorkerTaskRecord,
)
from jarvis.lexicon import Lexicon
from jarvis.memory.embedder import Embedder
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.proposal_store import ProposalStore
from jarvis.memory.retriever import RECALL_HEADER, Retriever
from jarvis.memory.task_store import TaskStore
from jarvis.memory.turn_log import TurnLog
from jarvis.personality import Personality
from jarvis.personality.prompt_library import PromptLibrary

GIST_HEADER = (
    "What you remember from reading the wiki: recollections, right in substance and thin on "
    "detail. The page itself is the authority."
)
FINISHED_WINDOW_S = 86_400
OPEN_TASK_STATES = frozenset({"queued", "running"})
TASK_WRITING_TRAITS = 2
UNTOLD_ITEMS = 10


class ContextAssembler:
    """The prompts Claude reads about the owner, Jarvis and the moment, per session, turn and task.

    Budgets count 4 characters per token. Prompt files go to `<data_dir>/run/responder/` and
    `<data_dir>/run/worker/`; role prompts come from the prompt library. `lexicon` supplies the
    terms line of the session prompt, which is left out without it.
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
        config: JarvisConfig,
    ):
        self._personality = personality
        self._retriever = retriever
        self._floor = RelevanceFloor(embedder, memories, config.memory.past_min_cosine)
        self._body = BodyFacts(config)
        self._memories = memories
        self._turns = turns
        self._tasks = tasks
        self._task_records = task_records
        self._faces = faces
        self._proposals = proposals
        self._lexicon = lexicon
        self._prompts = prompts
        self._owner = config.owner.name
        self._run_dir = config.paths.data_dir / "run"
        self._turn_chars = 4 * config.responder.context_budget_tokens
        self._recall_k = config.memory.recall_k
        self._recall_tokens = config.memory.recall_budget_tokens
        self._gists_k = config.memory.gists_per_turn
        self._terms_tokens = config.lexicon.terms_line_tokens
        self._constitution = config.character.constitution_sections
        self._spoken_record = config.voice.spoken_record_enabled

    async def for_turn(
        self,
        conversation_id: str,
        text: str,
        channel: Channel,
        before: float,
        exclude: set[str],
    ) -> TurnContext:
        """Returns the `<jarvis-context>` block of the responder turn answering `text`.

        The sections are `[spoken]`, `[time]`, `[perception]`, `[tasks]`, `[finished]`,
        `[delivered]`, `[untold]`, `[note]`, `[memories]`, `[gists]`, `[principles]` and
        `[character]`, in that order. `[spoken]` carries every assistant turn's spoken words in
        order and the owner's words now, while `voice.spoken_record_enabled` is on and an earlier
        assistant turn exists. `[tasks]` is always present and reads "nothing running" without a
        queued or running task; `[perception]` is present with a face source that has a human
        state; every other section is present when it has content. `[finished]` lists the tasks
        of this conversation finished in the last 24 hours and the finished tasks of the
        recalled episodes, `[note]` quotes the previous assistant turn
        when it was interrupted, `[delivered]` holds the proactive assistant turns since the last
        responder turn, and `[untold]` the expired undelivered proposals, of the latest 10, that
        pass the relevance floor against `text`. `[memories]` holds the recalled items outside
        the session prompt and the turn's principles that pass the relevance floor; `[gists]`
        the gist slot; `[character]` the scoped traits and, on every refresh turn, the refresh
        lines. At the token budget the lowest-scored memories go first, then the second gist,
        then the last principles, then the refresh lines.

        Args:
            conversation_id: The conversation of the turn.
            text: What the owner said.
            channel: The channel the owner said it on.
            before: The turn's start; the turns of the conversation before it are its past.
            exclude: The memory and trait ids already in the session prompt.

        Returns:
            The context block and the memory and trait ids it injects.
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
        tags = self._personality.scope.tags(text, channel, now)
        block = await self._personality.self_model.for_scope(tags, exclude)
        rules = list(zip(block.text.splitlines(), block.ids, strict=True))
        recalled = await self._retriever.recall(
            text, conversation_id, self._recall_k, self._recall_tokens
        )
        items = await self._floor.keep(recalled, {record.turn_id for record in earlier})
        bullets = [
            (self._item_line(item, now), item.ref if item.source == "memory" else None)
            for item in items
            if item.ref not in exclude and item.ref not in block.ids
        ]
        fixed = []
        if (record := self._said_aloud(earlier, text)) is not None:
            fixed.append(_section("spoken", [record]))
        fixed.append(_section("time", [await self._personality.time.block(now, conversation)]))
        state = None if self._faces is None else self._faces.latest_state()
        if state is not None:
            fixed.append(_section("perception", [state.description]))
        fixed.append(_section("tasks", self.tasks(now) or ["nothing running"]))
        if finished := await self._finished(
            now, conversation_id, [ref for _, ref in bullets if ref]
        ):
            fixed.append(_section("finished", finished))
        if delivered := _delivered(earlier):
            fixed.append(_section("delivered", delivered))
        if untold := await self._untold(text, now):
            fixed.append(_section("untold", untold))
        replies = [record for record in earlier if record.speaker == "assistant"]
        if replies and replies[-1].was_interrupted:
            note = (
                f"Your previous answer was interrupted; {self._owner} heard: "
                f'"{replies[-1].text}"'
            )
            fixed.append(_section("note", [note]))
        gists = await self._gists(text, now)
        index = 1 + sum(record.speaker == "user" for record in earlier)
        character = await self._personality.character.for_turn(text, tags, exclude, index)
        traits = list(zip(character.text.splitlines(), character.ids, strict=True))
        parts = (fixed, bullets, gists, rules, traits)
        while len(_context(*parts)) > self._turn_chars and bullets:
            bullets.pop()
        while len(_context(*parts)) > self._turn_chars and len(gists) > 1:
            gists.pop()
        while len(_context(*parts)) > self._turn_chars and rules:
            rules.pop()
        while len(_context(*parts)) > self._turn_chars and traits and traits[-1][1] in exclude:
            traits.pop()
        return TurnContext(
            text=_context(*parts),
            injected_ids=[ref for _, ref in [*bullets, *gists, *rules, *traits] if ref is not None],
        )

    def _said_aloud(self, earlier: list[TurnRecord], text: str) -> str | None:
        """Returns every assistant turn's spoken words in order and the owner's next words."""
        if not self._spoken_record:
            return None
        spoken = " ".join(
            " ".join(part for part in (turn.bridge_text, turn.text) if part)
            for turn in earlier
            if turn.speaker == "assistant"
        )
        if not spoken:
            return None
        owner_words = text.strip()
        if owner_words and owner_words[-1] not in ".!?":
            owner_words += "."
        return (
            "What you said aloud, as the voice spoke it: "
            f"{spoken} Then the owner said: {owner_words} "
            "If the voice changed your meaning, say so and correct it in your reply."
        )

    async def session_prompt(
        self, job_id: str, summary: str | None, carried: list[str]
    ) -> SessionPrompt:
        """Writes the system prompt of the responder session `job_id` and returns it.

        The file holds, in order: the constitution sections of `core.md` byte for byte,
        `responder.md`, "## Who I am now", "## My body" and "## Where I live" from the running
        config, the session self-model without its stances, which reach a turn only through
        recall, the terms line, and, for a session that continues a conversation, "## This
        conversation so far" with `summary` and the `carried` lines word for word.

        Args:
            job_id: The job id of the session, the name of the file.
            summary: The summary of the conversation before `carried`, if any.
            carried: The most recent lines of the conversation, one speaker line each.

        Returns:
            The file and the memory and trait ids it injects.
        """
        parts = [
            self._personality.core.sections(self._constitution),
            self._prompts.text("responder").strip(),
        ]
        ids = []
        character = await self._personality.character.for_session()
        if character.ids:
            parts.append(f"## Who I am now\n{character.text}")
            ids += character.ids
        parts += [self._body.body(), self._body.home()]
        block = await self._personality.self_model.for_session()
        stances = {m.id for m in await self._memories.get(block.ids) if m.kind == "stance"}
        rules = [
            (line, ref)
            for line, ref in zip(block.text.splitlines(), block.ids, strict=True)
            if ref not in stances
        ]
        if rules:
            parts.append("## Your self-model\n" + "\n".join(line for line, _ in rules))
            ids += [ref for _, ref in rules]
        if self._lexicon is not None and (line := self._lexicon.terms_line(self._terms_tokens)):
            parts.append(line)
        path = self._run_dir / "responder" / f"{job_id}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "\n\n".join(parts) + "\n"
        if summary is not None or carried:
            text += "\n" + self._conversation(summary, carried)
        path.write_text(text)
        return SessionPrompt(path=path, injected_ids=ids)

    async def for_task(self, request: TaskRequest) -> TaskContext:
        """Writes the system prompt of a worker task and returns it with the task's user prompt.

        The system prompt holds `worker.md`, "## Where I live", the `Voice` section of `core.md`
        with at most 2
        `taste_writing` trait lines, the principles scoped `wiki_fact` or `wiki_summary`, and the
        time block. The user prompt holds the question, the last 6 turns of its conversation, and
        the other memories recalled for it.
        """
        now = time.time()
        block = await self._personality.self_model.for_scope(["wiki_fact", "wiki_summary"], set())
        writing = await self._personality.character.for_task(TASK_WRITING_TRAITS)
        voice = "\n".join(filter(None, [self._personality.core.section("Voice"), writing.text]))
        system = [self._prompts.text("worker").strip(), self._body.home(), f"## Voice\n{voice}"]
        if block.ids:
            system.append(f"## Your principles for wiki answers\n{block.text}")
        system.append(f"## Time\n{await self._personality.time.block(now, None)}")
        path = self._run_dir / "worker" / f"{request.task_id}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n\n".join(system) + "\n")
        prompt = [f"Question: {request.question}"]
        if request.conversation_id is not None:
            turns = (await self._turns.conversation(request.conversation_id))[-6:]
            lines = [f"{self._speaker(record)}: {record.text}" for record in turns]
            prompt.append("Recent conversation:\n" + "\n".join(lines))
        recalled = await self._retriever.recall(
            request.question, request.conversation_id, self._recall_k, self._recall_tokens
        )
        items = [item for item in recalled if item.ref not in block.ids]
        if items:
            prompt.append("\n".join([RECALL_HEADER, *(self._item_line(i, now) for i in items)]))
        return TaskContext(
            system_prompt_path=path,
            prompt="\n\n".join(prompt),
            injected_ids=block.ids
            + writing.ids
            + [item.ref for item in items if item.source == "memory"],
        )

    async def recall_deep(self, query: str, since: str | None, until: str | None) -> str:
        """Returns the deep-recall block for `query`: active and archived memories and past turns.

        `since` and `until` are ISO 8601 dates or date-times in local time that bound the creation
        time when set.
        """
        now = time.time()
        parse = self._personality.time.parse
        items = await self._retriever.recall_deep(
            query,
            None if since is None else parse(since),
            None if until is None else parse(until),
        )
        if not items:
            return "No saved memories or past turns match."
        return "\n".join([RECALL_HEADER, *(self._item_line(item, now) for item in items)])

    def tasks(self, now: float) -> list[str]:
        """Returns one line per queued or running task: id, status, age, effort and question."""
        return [
            f"{record.task_id} | {record.status} | "
            f"{self._personality.time.duration(now - record.created_ts)} old | "
            f"effort {record.effort} | {record.question}"
            for record in self._tasks.running()
        ]

    async def _finished(
        self, now: float, conversation_id: str, recalled: list[str]
    ) -> list[str]:
        lines = []
        seen = set()
        for record in await self._task_records.finished_since(now - FINISHED_WINDOW_S):
            if record.conversation_id != conversation_id:
                continue
            lines.append(self._finished_line(record, now))
            seen.add(record.task_id)
        episodes = [
            memory for memory in await self._memories.get(recalled) if memory.kind == "episode"
        ]
        for episode in episodes:
            for task_id in episode.attrs.get("task_ids", []):
                record = await self._task_records.get(task_id)
                if task_id in seen or record is None or record.status in OPEN_TASK_STATES:
                    continue
                seen.add(task_id)
                lines.append(self._finished_line(record, now))
        return lines

    def _finished_line(self, record: WorkerTaskRecord, now: float) -> str:
        outcome = "answer delivered" if record.status == "done" else record.status
        question = " ".join(record.question.split()[:12])
        when = record.created_ts if record.finished_ts is None else record.finished_ts
        return f"finished {self._personality.time.ago(when, now)}, {outcome}: {question}"

    async def _untold(self, text: str, now: float) -> list[str]:
        things = [
            proposal.instruction or proposal.text
            for proposal in await self._proposals.pending()
            if proposal.expires_ts <= now
        ][-UNTOLD_ITEMS:]
        relevant = await self._floor.matching(things, text)
        if not relevant:
            return []
        return [f"Things you wanted to tell {self._owner}:", *(f"- {thing}" for thing in relevant)]

    async def _gists(self, query: str, now: float) -> list[tuple[str, str | None]]:
        items = await self._retriever.gists(query, self._gists_k)
        titles = {
            memory.id: memory.attrs["title"]
            for memory in await self._memories.get([item.ref for item in items])
        }
        return [
            (
                f"- {item.ref} | gist | {titles[item.ref]} | read "
                f"{self._personality.time.ago(item.created_ts, now)} | {item.text}",
                item.ref,
            )
            for item in items
        ]

    def _conversation(self, summary: str | None, carried: list[str]) -> str:
        lines = [
            "## This conversation so far",
            f"You are in the middle of a conversation with {self._owner}; the next message "
            "continues it.",
        ]
        if summary is not None:
            lines += ["Earlier, in summary:", summary]
        if carried:
            lines += ["Most recently, word for word:", *carried]
        return "\n".join(lines) + "\n"

    def _item_line(self, item: RecalledItem, now: float) -> str:
        return (
            f"- {item.ref} | {item.kind} | {self._personality.time.ago(item.created_ts, now)} | "
            f"confidence {item.confidence:.2f} | {item.text}"
        )

    def _speaker(self, record: TurnRecord) -> str:
        return self._owner if record.speaker == "user" else "Jarvis"


def _section(tag: str, lines: list[str]) -> str:
    return f"[{tag}] " + "\n".join(lines)


def _context(
    fixed: list[str],
    bullets: list[tuple[str, str | None]],
    gists: list[tuple[str, str | None]],
    rules: list[tuple[str, str]],
    traits: list[tuple[str, str]],
) -> str:
    sections = list(fixed)
    if bullets:
        sections.append(_section("memories", [RECALL_HEADER, *(line for line, _ in bullets)]))
    if gists:
        sections.append(_section("gists", [GIST_HEADER, *(line for line, _ in gists)]))
    if rules:
        sections.append(_section("principles", [line for line, _ in rules]))
    if traits:
        sections.append(_section("character", [line for line, _ in traits]))
    return "\n".join(["<jarvis-context>", *sections, "</jarvis-context>"])


def _delivered(turns: list[TurnRecord]) -> list[str]:
    delivered: list[str] = []
    for record in turns:
        if record.speaker == "assistant":
            delivered = [*delivered, record.text] if record.end_of_turn_mode == "proactive" else []
    return delivered
