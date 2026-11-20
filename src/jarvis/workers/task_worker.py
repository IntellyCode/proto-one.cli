import asyncio
import uuid
from collections.abc import Awaitable, Callable, Collection
from pathlib import Path
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server, tool
from loguru import logger

from jarvis.brain.recall_schema import RECALL_DEEP_DESCRIPTION, RECALL_DEEP_SCHEMA
from jarvis.bus import EventBus
from jarvis.config.workers_config import WorkersConfig
from jarvis.contracts import (
    HandoverState,
    IdentityBand,
    TaskRequest,
    WorkerStreamKind,
    WorkerTaskRecord,
)
from jarvis.places.file_search_tools import FileSearchTools
from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sdk.read_check import ReadCheck
from jarvis.sdk.read_tools import READ_TOOLS
from jarvis.sdk.rolling_handover import RollingHandover
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.tool_reply import READ_ONLY, text
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.workers.session_lost_error import SessionLostError
from jarvis.workers.worker_answer import WorkerAnswer
from jarvis.workers.worker_feed import WorkerFeed
from jarvis.workers.worker_options import WorkerOptions
from jarvis.workers.worker_questions import WorkerQuestions
from jarvis.workers.worker_session import WorkerSession

if TYPE_CHECKING:
    from jarvis.brain.task_context import TaskContext
    from jarvis.places.file_search import FileSearch

WEB_TOOLS = ["WebSearch", "WebFetch"]
AGENT_TOOLS = ["Agent"]
REPAIR_PROMPT = "Return only the JSON object."
RESTART_PROMPT = (
    "Your session restarted while you worked. Continue the task where you left off and finish "
    "with the whole answer in the output form."
)
FRESH_PROMPT = (
    "{brief}\n\n[Lead] This task ran before in a session that has closed, and it continues "
    "here in a fresh one. {history}Continue the task and finish with the whole answer in the "
    "output form."
)
SEED_PROMPT = (
    "{brief}\n\n[Lead] Your work continues in a fresh session. Your notes of the earlier work:\n"
    "{summary}\n\nThe latest stretch of your work, word for word:\n{lines}\n\nReply with the "
    'JSON object whose speech is "ready".'
)
THINK_SCHEMA = {
    "type": "object",
    "properties": {
        "question": {
            "type": "string",
            "description": (
                "One clear question, with the options you see and the one you would take."
            ),
        }
    },
    "required": ["question"],
}
THINK_DESCRIPTION = (
    "Puts a question to the lead who set you this task, when a choice that changes the result "
    "needs the lead's word, or when the work needs write access to a folder: then name the "
    "folder's absolute path and the reason. The answer arrives as your next message."
)


class TaskWorker:
    """Runs a task in its own persisted Opus session, round after round, at the task's effort.

    The first round opens the session with the brief from `context`, built once per task; the
    session stays open after the answer and each later round resumes it. The session works in the
    task's folder with `Read`, `Glob` and `Grep` over the root folder and the trusted folders,
    writes in the task's write folders, and carries the credential deny rules of `WorkerPolicy`;
    `WebSearch` and `WebFetch` join them when `allow_web` is set. The reply validates against
    `WorkerAnswer`; a reply that fails validation gets one repair query in the same session,
    and a second failure raises. `flush` sends the task's waiting messages into its live round.
    The session's stream goes to `feed`, the ring the worker view reads, and every tool call is
    also kept in `steps`. The session carries the `think` tool, which calls `ask_lead`:
    `ask_lead` adds the question to the feed, records it in `questions` and returns its line at
    once; the answer arrives as the task's next message through the port `bind` gives. Each
    question put through `think` joins the stream.
    With `recall`, the session also carries `recall_deep`, which searches every saved memory and
    past turn with the bands of the task's context and the task's question as the words of the
    request. A task the owner started inside a conversation, `owner_started` on its record with a
    conversation id, also carries the Mac tools `mac_tools` returns for the task and, with
    `chrome`, the Claude in Chrome tools, Chrome opening on the first browser call. A task with
    `screen` on its record also carries the screen tools `screen_tools` returns for the task, and
    each round's query carries the owner's screen as the content blocks `screen_view` returns for
    the task. A
    task the owner started also carries, with `show_tools`, the panel and artifact tools, whose
    file reads follow the session's read rules.
    `workspace` returns a replacement working folder for a task, which becomes its `cwd` and its
    one write root. A session that fails to reopen gives way to a fresh session with the same
    options, whose first query carries the brief, the task's latest answer and the round's
    message; the record then carries the fresh session's id. Every returned record carries the
    session's id and its working folder as `cwd`. `read_check` returns the read rules a task's
    session opened with.

    With `summarise`, a task whose record is `persistent` is a companion: its context rolls
    through `RollingHandover` at the config's four numbers, a handover opening a fresh session
    seeded with the brief, the summary and the carried lines while the live session serves, and
    the next round starting with the lines the new session missed. A companion's options open
    with the CLI's auto-compaction off and `persistent_budget_usd` as its cap. `warm` opens a
    restored task's session, `snapshot` and `restore` carry a companion's rolling state across a
    reload, and `drop` closes and forgets it.

    With `plugins`, every session the worker opens, companions and relaunches included, loads
    the plugin roots `plugins` returns at that moment and holds the `Skill` tool.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        context: Callable[[TaskRequest], Awaitable["TaskContext"]],
        config: WorkersConfig,
        wiki_dir: Path,
        policy: WorkerPolicy,
        bus: EventBus,
        *,
        workspace: Callable[[WorkerTaskRecord], Awaitable[Path | None]] | None = None,
        recall: Callable[
            [str, str | None, str | None, dict[str, IdentityBand], str], Awaitable[str]
        ]
        | None = None,
        search: "FileSearch | None" = None,
        chrome: Callable[[], Awaitable[bool]] | None = None,
        mac_tools: Callable[[str, str | None], list[SdkMcpTool[Any]]] = lambda task_id, core: [],
        screen_tools: Callable[[str, str | None], list[SdkMcpTool[Any]]] = lambda task_id, core: [],
        screen_view: Callable[[str, str | None], Awaitable[list[dict[str, Any]]]] | None = None,
        show_tools: Callable[[str, str, ReadCheck], list[SdkMcpTool[Any]]] | None = None,
        summarise: Callable[[str | None, list[str], str], Awaitable[str]] | None = None,
        plugins: Callable[[], list[Path]] = list,
    ):
        self._gateway = gateway
        self._context = context
        self._config = config
        self._wiki_dir = wiki_dir
        self._policy = policy
        self._bus = bus
        self.feed = WorkerFeed(bus, config.view_entries)
        self._trusted = policy.trusted()
        self._workspace = workspace
        self._recall = recall
        self._search = search
        self._chrome = chrome
        self._mac_tools = mac_tools
        self._screen_tools = screen_tools
        self._screen_view = screen_view
        self._show_tools = show_tools
        self._summarise = summarise
        self._plugins = plugins
        self._builtin_tools = [
            *READ_TOOLS, *AGENT_TOOLS, *(WEB_TOOLS if config.allow_web else [])
        ]
        self._sessions: dict[str, WorkerSession] = {}
        self._contexts: dict[str, TaskContext] = {}
        self._checks: dict[str, ReadCheck] = {}
        self._cores: dict[str, str | None] = {}
        self._handovers: dict[str, RollingHandover[WorkerSession, None]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._workspaces: dict[str, Path | None] = {}
        self._caught_up: dict[str, list[str]] = {}
        self._restored: dict[str, HandoverState] = {}
        self.steps: dict[str, list[tuple[float, str]]] = {}
        self.questions = WorkerQuestions(self.session, bus)

    def bind(self, questions: WorkerQuestions):
        """Takes the questions object the pool serves, whose answers start a round."""
        self.questions = questions

    async def ask_lead(
        self,
        task_id: str,
        core: str | None,
        text: str,
        question_id: str | None = None,
        action_id: str | None = None,
    ) -> str:
        """Puts `text` to the lead as an open question of the task.

        `action_id` marks the gate's approval question of a staged action. Returns the line the
        worker reads.
        """
        self.feed.add(task_id, core, "question", text)
        return await self.questions.ask(task_id, core, text, question_id, action_id)

    async def run(
        self,
        record: WorkerTaskRecord,
        prompt: str | None = None,
        inbox: list[str] | None = None,
    ) -> WorkerTaskRecord:
        """Runs one round of the task and returns the record carrying its answer.

        The first call for a task builds its context and keeps it; every later round reuses it.
        The first round sends the brief; a later round sends `prompt` headed `[Lead]`. The
        round keeps `inbox`, whose waiting messages it sends each as its own query. The answer
        validates against `WorkerAnswer`; a reply that fails gets one repair query, and a second
        failure raises. The session stays open.

        Args:
            record: The running task.
            prompt: The follow-up message of a later round, or the restart line of a task
                restored after a reload.
            inbox: The task's waiting messages; the pool keeps the list and `flush` reads it.

        Returns:
            The task with the answer's speech, detail, sources, evidence, places, the summed
            cost of its results and the ids injected into its context.

        Raises:
            ValueError: When the reply to the repair query still fails validation.
        """
        inbox = [] if inbox is None else inbox
        context = self._contexts.get(record.task_id)
        if context is None:
            context = await self._context(record)
            self._contexts[record.task_id] = context
        session = self._sessions.get(record.task_id)
        if session is None:
            workspace = None if self._workspace is None else await self._workspace(record)
            self._workspaces[record.task_id] = workspace
            session = self._session_for(
                record, context.system_prompt_path, workspace, self._owned(record)
            )
        if prompt is None:
            query = context.prompt
        elif prompt == RESTART_PROMPT:
            session.started = True
            query = f"[Lead] {prompt}"
        elif record.round > 1:
            query = f"[Lead] {prompt}"
        else:
            query = f"{context.prompt}\n\n[Lead] {prompt}"
        handover = self._handover_for(record, context) if self._rolling(record) else None
        try:
            session, text, result, results = await self._ask(
                record, session, query, inbox, handover
            )
        except SessionLostError as lost:
            logger.warning(
                "Task {} continues in a fresh session: {} ({})",
                record.task_id,
                lost,
                lost.__cause__,
            )
            session = self._fresh(record, session)
            query = FRESH_PROMPT.format(brief=context.prompt, history=_history(record, prompt))
            text, result, results = await session.run(query, inbox)
        costs = [item.cost_usd for item in results]
        try:
            answer = _answer(text)
        except ValueError:
            text, result, repair = await session.run(REPAIR_PROMPT, inbox)
            costs.extend(item.cost_usd for item in repair)
            answer = _answer(text)
        if handover is not None:
            handover.watch(result.context_tokens)
        return record.model_copy(
            update={
                "speech": answer.speech,
                "detail": answer.detail,
                "sources": answer.sources,
                "evidence": answer.evidence,
                "places": answer.places,
                "cost_usd": sum(cost or 0.0 for cost in costs),
                "injected_ids": context.injected_ids,
                "session_id": session.session_id,
                "cwd": str(session.options.cwd),
            }
        )

    async def _ask(
        self,
        record: WorkerTaskRecord,
        session: WorkerSession,
        query: str,
        inbox: list[str],
        handover: RollingHandover[WorkerSession, None] | None,
    ) -> tuple[WorkerSession, str, RunResult, list[RunResult]]:
        """Sends one round's query under the task's handover lock and returns its session.

        A companion's round runs on the live session and starts with the caught-up lines that
        session lacks.
        """
        if handover is None:
            session.view = self._view_for(record)
            return session, *await session.run(await self._viewed(record, query), inbox)
        async with self._locks[record.task_id]:
            session = self._sessions[record.task_id]
            session.view = self._view_for(record)
            if handover.session is not session:
                handover.attach(session, session.session_id)
            caught_up = self._caught_up.pop(record.task_id, [])
            if caught_up:
                query = (
                    "[Lead] The latest stretch of your work, which this session lacks:\n"
                    + "\n".join(caught_up)
                    + "\n\n"
                    + query
                )
            return session, *await session.run(await self._viewed(record, query), inbox)

    def _view_for(
        self, record: WorkerTaskRecord
    ) -> Callable[[str], Awaitable[str | list[dict[str, Any]]]] | None:
        """Returns the step that attaches the owner's screen to a screen task's messages."""
        if not record.screen or self._screen_view is None:
            return None
        return lambda text: self._viewed(record, text)

    async def _viewed(
        self, record: WorkerTaskRecord, query: str
    ) -> str | list[dict[str, Any]]:
        """Returns a screen task's query with the owner's screen attached, else the query."""
        if not record.screen or self._screen_view is None:
            return query
        view = await self._screen_view(record.task_id, record.core)
        return [{"type": "text", "text": query}, *view] if view else query

    async def flush(self, task_id: str):
        """Sends the task's waiting messages into its live round."""
        session = self._sessions.get(task_id)
        if session is not None:
            await session.flush()

    def forget(self, task_id: str):
        """Drops the task's session, the context built for it and its read rules."""
        self._sessions.pop(task_id, None)
        self._contexts.pop(task_id, None)
        self._checks.pop(task_id, None)

    def read_check(self, task_id: str) -> ReadCheck | None:
        """Returns the read and write rules of the task's open session, or None before one opens."""
        return self._checks.get(task_id)

    async def interrupt(self, task_id: str):
        """Interrupts the running query of the task and clears its open questions."""
        self.questions.cancel(task_id)
        session = self._sessions.get(task_id)
        if session is not None:
            await session.interrupt()

    async def close(self, task_id: str):
        """Closes the task's session, clears its open questions and leaves it on disk.

        A companion's handover stops in flight; its lines and summary stay.
        """
        self.questions.cancel(task_id)
        session = self._sessions.get(task_id)
        if session is not None:
            await session.close()
        handover = self._handovers.get(task_id)
        if handover is not None:
            await handover.close()

    async def warm(self, record: WorkerTaskRecord):
        """Builds the task's context and session and opens the session.

        Any error is logged and the session opens on the next round.
        """
        try:
            context = self._contexts.get(record.task_id)
            if context is None:
                context = await self._context(record)
                self._contexts[record.task_id] = context
            session = self._sessions.get(record.task_id)
            if session is None:
                workspace = None if self._workspace is None else await self._workspace(record)
                self._workspaces[record.task_id] = workspace
                session = self._session_for(
                    record, context.system_prompt_path, workspace, self._owned(record)
                )
            session.started = True
            await session.open()
        except Exception:
            logger.exception("Task {} could not warm its session", record.task_id)

    def snapshot(self, task_id: str) -> HandoverState:
        """Returns the task's summary, lines and caught-up lines.

        A task whose handover is absent returns the state `restore` kept for it.
        """
        handover = self._handovers.get(task_id)
        if handover is None:
            state = self._restored.get(task_id)
            return HandoverState(summary=None, lines=[], pending=[]) if state is None else state
        return HandoverState(
            summary=handover.summary,
            lines=list(handover.lines),
            pending=list(self._caught_up.get(task_id, [])),
        )

    def restore(self, task_id: str, state: HandoverState):
        """Keeps `state` until the task's handover is built from it."""
        self._restored[task_id] = state

    async def drop(self, task_id: str):
        """Closes and forgets the task's handover, its window and its caught-up lines."""
        handover = self._handovers.pop(task_id, None)
        if handover is not None:
            await handover.close()
        self._restored.pop(task_id, None)
        self._caught_up.pop(task_id, None)
        self._workspaces.pop(task_id, None)
        self._locks.pop(task_id, None)
        self.forget(task_id)

    async def close_idle(
        self,
        now: float,
        held: set[str],
        showing: set[str],
        companions: Collection[str] = (),
    ) -> list[str]:
        """Closes every open session without work in flight whose idle time passed its limit.

        The limit is `persistent_idle_s` for a task in `companions`, `held_close_s` for a task
        in `held` and `idle_close_s` for every other; a companion whose limit is `never` stays
        open.

        Args:
            now: The time the idle stretches are measured to.
            held: The ids of the tasks whose results wait held until the owner asks.
            showing: The ids of the tasks whose panels are on the owner's screen; their sessions
                stay open.
            companions: The ids of the living persistent tasks.

        Returns:
            The ids of the tasks whose sessions closed.
        """
        closed: list[str] = []
        for task_id, session in list(self._sessions.items()):
            if not session.opened or session.busy:
                continue
            if task_id in showing:
                continue
            idle = now - session.last_activity
            if task_id in companions:
                limit = self._config.persistent_idle_s
                if limit == "never":
                    continue
            elif task_id in held:
                limit = self._config.held_close_s
            else:
                limit = self._config.idle_close_s
            if idle <= limit:
                continue
            logger.info("Task {} closed after {:.0f} s idle", task_id, idle)
            await self.close(task_id)
            closed.append(task_id)
        return closed

    def session(self, task_id: str) -> WorkerSession | None:
        """Returns the task's session, or None when it has none."""
        return self._sessions.get(task_id)

    def sessions(self) -> dict[str, WorkerSession]:
        """Returns the run's sessions by task id."""
        return dict(self._sessions)

    def last_step(self, task_id: str) -> tuple[float, str] | None:
        """Returns the time and line of the task's latest step, or None."""
        steps = self.steps.get(task_id)
        return steps[-1] if steps else None

    def core(self, task_id: str) -> str | None:
        """Returns the core that carries the task, or None."""
        return self._cores.get(task_id)

    def _owned(self, record: WorkerTaskRecord) -> bool:
        """Returns whether the task's session carries the Mac tools and the Chrome tools."""
        return record.owner_started and record.conversation_id is not None

    def _rolling(self, record: WorkerTaskRecord) -> bool:
        """Returns whether the task is a companion whose context rolls."""
        return record.persistent and self._summarise is not None

    def _handover_for(
        self, record: WorkerTaskRecord, context: "TaskContext"
    ) -> RollingHandover[WorkerSession, None]:
        """Returns the task's handover, building it on its first use of this run.

        A state `restore` kept seeds the handover's summary and lines; its pending lines become
        the task's caught-up lines.
        """
        handover = self._handovers.get(record.task_id)
        if handover is not None:
            return handover
        workspace = self._workspaces.get(record.task_id)
        owned = self._owned(record)
        handover = RollingHandover(
            handover_at=self._config.handover_at,
            force_at=self._config.force_at,
            carry_verbatim=self._config.carry_verbatim,
            summarise=self._summarise,
            open_session=lambda summary, carried: self._seed(
                record, context, workspace, owned, summary, carried
            ),
            close=lambda session: session.close(),
            install=lambda session, extra, caught_up: self._install(record, session, caught_up),
            lock=self._locks.setdefault(record.task_id, asyncio.Lock()),
            label=f"Worker {record.task_id}",
        )
        state = self._restored.pop(record.task_id, None)
        if state is not None:
            handover.restore(state.summary, state.lines)
            self._caught_up[record.task_id] = list(state.pending)
        self._handovers[record.task_id] = handover
        return handover

    async def _seed(
        self,
        record: WorkerTaskRecord,
        context: "TaskContext",
        workspace: Path | None,
        owned: bool,
        summary: str | None,
        carried: list[str],
    ) -> tuple[WorkerSession, str, None]:
        """Opens a session and seeds it with the brief, the summary and the carried lines."""
        session = WorkerSession(
            self._gateway,
            self._options(record, context.system_prompt_path, workspace, owned),
            str(uuid.uuid4()),
            on_stream=lambda kind, text, is_error, agent: None,
        )
        query = SEED_PROMPT.format(
            brief=context.prompt,
            summary=summary or "none",
            lines="\n".join(carried),
        )
        await session.run(query, [])
        return session, session.session_id, None

    async def _install(
        self, record: WorkerTaskRecord, session: WorkerSession, caught_up: list[str]
    ):
        """Makes the handed-over session the task's live one."""
        session.on_stream = lambda kind, text, is_error, agent: self._stream(
            record.task_id, record.core, kind, text, is_error, agent
        )
        self._sessions[record.task_id] = session
        self._caught_up[record.task_id] = list(caught_up)

    def _session_for(
        self,
        record: WorkerTaskRecord,
        system_prompt: Path,
        workspace: Path | None = None,
        owned: bool = False,
    ) -> WorkerSession:
        session = self._sessions.get(record.task_id)
        if session is not None:
            return session
        session = WorkerSession(
            self._gateway,
            self._options(record, system_prompt, workspace, owned),
            record.session_id or str(uuid.uuid4()),
            on_stream=lambda kind, text, is_error, agent: self._stream(
                record.task_id, record.core, kind, text, is_error, agent
            ),
        )
        session.started = record.round > 1
        self._sessions[record.task_id] = session
        self._cores[record.task_id] = record.core
        return session

    def _fresh(self, record: WorkerTaskRecord, lost: WorkerSession) -> WorkerSession:
        session = WorkerSession(
            self._gateway,
            lost.options,
            str(uuid.uuid4()),
            on_stream=lambda kind, text, is_error, agent: self._stream(
                record.task_id, record.core, kind, text, is_error, agent
            ),
        )
        self._sessions[record.task_id] = session
        return session

    def _stream(
        self, task_id: str, core: str | None, kind: WorkerStreamKind, text: str,
        is_error: bool, agent: str | None,
    ):
        entry = self.feed.add(task_id, core, kind, text, is_error, agent)
        if agent is not None or kind == "agent":
            return
        if kind == "call":
            self.steps.setdefault(task_id, []).append((entry.ts, text))
        handover = self._handovers.get(task_id)
        if handover is None:
            return
        if kind == "prompt":
            handover.lines.append(text)
        elif kind == "text":
            handover.lines.append(f"[You] {text}")
        elif kind == "call":
            handover.lines.append(f"[Step] {text}")

    def _options(
        self,
        record: WorkerTaskRecord,
        system_prompt: Path,
        workspace: Path | None = None,
        owned: bool = False,
    ) -> WorkerOptions:
        cwd = Path(record.cwd) if record.cwd else self._wiki_dir
        write_roots = [Path(path) for path in record.writes]
        if workspace is not None:
            cwd = workspace
            write_roots = [workspace]
        writes = bool(record.writes)
        jarvis = any(
            Path(folder).resolve().is_relative_to(root)
            for folder in record.writes
            for root in self._policy.jarvis_roots()
        )
        read_roots = [self._wiki_dir, *self._trusted]
        deny = self._policy.deny(jarvis=jarvis)
        check = ReadCheck(read_roots, deny, cwd, write_roots)
        self._checks[record.task_id] = check
        tools = self._tools(record, owned, check)
        rolling = self._rolling(record)
        return WorkerOptions(
            effort=record.effort,
            job_id=record.task_id,
            system_prompt=system_prompt,
            cwd=cwd,
            tools=self._builtin_tools,
            read_roots=read_roots,
            write_roots=write_roots,
            writes=writes,
            trusted=any(cwd.is_relative_to(folder) for folder in self._trusted),
            settings=self._policy.write(record.task_id, writes=writes, jarvis=jarvis),
            deny=deny,
            max_budget_usd=(
                self._config.persistent_budget_usd
                if rolling
                else self._config.max_budget_usd[record.effort]
            ),
            worker_mcp=create_sdk_mcp_server("jarvis", tools=tools),
            mcp_tools=[definition.name for definition in tools],
            model=record.model,
            loop_guard=True,
            chrome=self._chrome if owned else None,
            auto_compact=not rolling,
            tool_search=self._config.tool_search,
            plugins=self._plugins(),
        )

    def _tools(
        self, record: WorkerTaskRecord, owned: bool, check: ReadCheck
    ) -> list[SdkMcpTool[Any]]:
        """Returns the task's tools.

        `think`, `recall_deep` when the worker has `recall`, `find_files` over its readable
        folders when it has `search`, the Mac tools when `owned`, the screen tools when `owned`
        and the record's `screen` holds, and the panel and artifact tools for an owned task when
        the worker has `show_tools`.
        """

        async def ask(args: dict[str, Any]) -> dict[str, Any]:
            answer = await self.ask_lead(record.task_id, record.core, args["question"])
            return text(answer)

        async def search(args: dict[str, Any]) -> dict[str, Any]:
            context = self._contexts[record.task_id]
            found = await self._recall(
                args["query"],
                args.get("since"),
                args.get("until"),
                context.present,
                record.question,
            )
            return text(found)

        tools = [tool("think", THINK_DESCRIPTION, THINK_SCHEMA)(ask)]
        if self._recall is not None:
            tools.append(
                tool("recall_deep", RECALL_DEEP_DESCRIPTION, RECALL_DEEP_SCHEMA, READ_ONLY)(
                    search
                )
            )
        if self._search is not None:
            tools += FileSearchTools(self._search, [self._wiki_dir, *self._trusted]).tools
        if owned:
            tools.extend(self._mac_tools(record.task_id, record.core))
        if owned and record.screen:
            tools.extend(self._screen_tools(record.task_id, record.core))
        if owned and self._show_tools is not None:
            tools += self._show_tools(record.task_id, record.core or record.task_id, check)
        return tools


def _answer(text: str) -> WorkerAnswer:
    return JsonReply.parse(text, WorkerAnswer)


def _history(record: WorkerTaskRecord, prompt: str | None) -> str:
    parts = []
    if record.speech or record.detail:
        parts.append(f"Your latest answer was:\n{record.speech or ''}\n{record.detail or ''}\n\n")
    if prompt is not None and prompt != RESTART_PROMPT:
        parts.append(f"The lead's latest message to you: {prompt}\n\n")
    return "".join(parts)
