import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, create_sdk_mcp_server, tool
from loguru import logger

from jarvis.brain.recall_schema import RECALL_DEEP_DESCRIPTION, RECALL_DEEP_SCHEMA
from jarvis.bus import EventBus
from jarvis.config.workers_config import WorkersConfig
from jarvis.contracts import IdentityBand, TaskRequest, WorkerStreamKind, WorkerTaskRecord
from jarvis.places.file_search_tools import FileSearchTools
from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sdk.read_check import ReadCheck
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

READ_TOOLS = ["Read", "Glob", "Grep"]
WEB_TOOLS = ["WebSearch", "WebFetch"]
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
READ_ONLY = ToolAnnotations(readOnlyHint=True)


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
    `screen` on its record also carries the screen tools `screen_tools` returns for the task. A
    task the owner started also carries, with `show_tools`, the panel and artifact tools, whose
    file reads follow the session's read rules.
    `workspace` returns a replacement working folder for a task, which becomes its `cwd` and its
    one write root. A session that fails to reopen gives way to a fresh session with the same
    options, whose first query carries the brief, the task's latest answer and the round's
    message; the record then carries the fresh session's id. Every returned record carries the
    session's id and its working folder as `cwd`. `read_check` returns the read rules a task's
    session opened with.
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
        show_tools: Callable[[str, str, ReadCheck], list[SdkMcpTool[Any]]] | None = None,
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
        self._show_tools = show_tools
        self._builtin_tools = READ_TOOLS + WEB_TOOLS if config.allow_web else READ_TOOLS
        self._sessions: dict[str, WorkerSession] = {}
        self._contexts: dict[str, TaskContext] = {}
        self._checks: dict[str, ReadCheck] = {}
        self._cores: dict[str, str | None] = {}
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
            owned = self._owned(record)
            session = self._session_for(record, context.system_prompt_path, workspace, owned)
        if prompt is None:
            query = context.prompt
        elif prompt == RESTART_PROMPT:
            session.started = True
            query = f"[Lead] {prompt}"
        elif record.round > 1:
            query = f"[Lead] {prompt}"
        else:
            query = f"{context.prompt}\n\n[Lead] {prompt}"
        try:
            text, _, results = await session.run(query, inbox)
        except SessionLostError as lost:
            logger.warning(
                "Task {} continues in a fresh session: {} ({})",
                record.task_id,
                lost,
                lost.__cause__,
            )
            session = self._fresh(record, session)
            query = FRESH_PROMPT.format(brief=context.prompt, history=_history(record, prompt))
            text, _, results = await session.run(query, inbox)
        costs = [result.cost_usd for result in results]
        try:
            answer = _answer(text)
        except ValueError:
            text, _, repair = await session.run(REPAIR_PROMPT, inbox)
            costs.extend(result.cost_usd for result in repair)
            answer = _answer(text)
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
        """Returns the read rules of the task's open session, or None before one opens."""
        return self._checks.get(task_id)

    async def interrupt(self, task_id: str):
        """Interrupts the running query of the task and clears its open questions."""
        self.questions.cancel(task_id)
        session = self._sessions.get(task_id)
        if session is not None:
            await session.interrupt()

    async def close(self, task_id: str):
        """Closes the task's session, clears its open questions and leaves it on disk."""
        self.questions.cancel(task_id)
        session = self._sessions.get(task_id)
        if session is not None:
            await session.close()

    async def close_idle(self, now: float, held: set[str], showing: set[str]) -> list[str]:
        """Closes every open session without work in flight whose idle time passed its limit.

        The limit is `held_close_s` for a task in `held` and `idle_close_s` for every other.

        Args:
            now: The time the idle stretches are measured to.
            held: The ids of the tasks whose results wait held until the owner asks.
            showing: The ids of the tasks whose panels are on the owner's screen; their sessions
                stay open.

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
            limit = self._config.held_close_s if task_id in held else self._config.idle_close_s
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
            on_stream=lambda kind, text, is_error: self._stream(
                record.task_id, record.core, kind, text, is_error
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
            on_stream=lambda kind, text, is_error: self._stream(
                record.task_id, record.core, kind, text, is_error
            ),
        )
        self._sessions[record.task_id] = session
        return session

    def _stream(
        self, task_id: str, core: str | None, kind: WorkerStreamKind, text: str,
        is_error: bool,
    ):
        entry = self.feed.add(task_id, core, kind, text, is_error)
        if kind == "call":
            self.steps.setdefault(task_id, []).append((entry.ts, text))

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
        check = ReadCheck(
            [self._wiki_dir, *self._trusted], self._policy.deny(jarvis=jarvis), cwd
        )
        self._checks[record.task_id] = check
        tools = self._tools(record, owned, check)
        return WorkerOptions(
            effort=record.effort,
            job_id=record.task_id,
            system_prompt=system_prompt,
            cwd=cwd,
            tools=self._builtin_tools,
            read_roots=[self._wiki_dir, *self._trusted],
            write_roots=write_roots,
            writes=writes,
            trusted=any(cwd.is_relative_to(folder) for folder in self._trusted),
            settings=self._policy.write(record.task_id, writes=writes, jarvis=jarvis),
            deny=self._policy.deny(jarvis=jarvis),
            max_budget_usd=self._config.max_budget_usd[record.effort],
            worker_mcp=create_sdk_mcp_server("jarvis", tools=tools),
            mcp_tools=[definition.name for definition in tools],
            model=record.model,
            loop_guard=True,
            chrome=self._chrome if owned else None,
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
            return {"content": [{"type": "text", "text": answer}]}

        async def search(args: dict[str, Any]) -> dict[str, Any]:
            context = self._contexts[record.task_id]
            text = await self._recall(
                args["query"],
                args.get("since"),
                args.get("until"),
                context.present,
                record.question,
            )
            return {"content": [{"type": "text", "text": text}]}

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
