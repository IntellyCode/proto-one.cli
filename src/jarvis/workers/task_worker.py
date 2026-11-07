from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING

from jarvis.config.workers_config import WorkersConfig
from jarvis.contracts.records.task_request import TaskRequest
from jarvis.contracts.records.worker_task_record import WorkerTaskRecord
from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_session import SdkSession
from jarvis.workers.worker_answer import WorkerAnswer

if TYPE_CHECKING:
    from jarvis.brain.task_context import TaskContext

WIKI_TOOLS = ["Read", "Glob", "Grep"]
WEB_TOOLS = ["WebSearch", "WebFetch"]
REPAIR_PROMPT = "Return only the JSON object."


class TaskWorker:
    """Runs each task in its own Opus session at the task's effort, confined to the wiki.

    The session's working directory is the wiki root and `Read`, `Glob` and `Grep` resolve inside
    it; `WebSearch` and `WebFetch` join them when `allow_web` is set. The final reply validates
    against `WorkerAnswer`; a reply that fails validation gets one repair query in the same
    session, and a second failure raises.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        context: Callable[[TaskRequest], Awaitable["TaskContext"]],
        config: WorkersConfig,
        wiki_dir: Path,
    ):
        self._gateway = gateway
        self._context = context
        self._config = config
        self._wiki_dir = wiki_dir
        self._tools = WIKI_TOOLS + WEB_TOOLS if config.allow_web else WIKI_TOOLS
        self._sessions: dict[str, SdkSession] = {}

    async def run(self, record: WorkerTaskRecord) -> WorkerTaskRecord:
        """Answers the task of `record` and returns `record` carrying the answer.

        Args:
            record: The running task.

        Returns:
            The task with the answer's speech, detail and sources, the summed cost of its
            queries and the ids injected into its context.

        Raises:
            ValueError: When the reply to the repair query still fails validation.
        """
        context = await self._context(record)
        effort = record.effort
        session = await self._gateway.open(
            "worker",
            effort,
            record.task_id,
            system_prompt=context.system_prompt_path,
            cwd=self._wiki_dir,
            max_turns=self._config.max_turns[effort],
            tools=self._tools,
            confine=[self._wiki_dir],
            tool_cap=self._config.tool_cap[effort],
            max_budget_usd=self._config.max_budget_usd[effort],
            stateless=True,
        )
        self._sessions[record.task_id] = session
        try:
            _, result = await session.text(context.prompt)
            costs = [result.cost_usd]
            try:
                answer = _answer(result)
            except ValueError:
                _, result = await session.text(REPAIR_PROMPT)
                costs.append(result.cost_usd)
                answer = _answer(result)
        finally:
            del self._sessions[record.task_id]
            await session.close()
        return record.model_copy(
            update={
                "speech": answer.speech,
                "detail": answer.detail,
                "sources": answer.sources,
                "cost_usd": sum(cost or 0.0 for cost in costs),
                "injected_ids": context.injected_ids,
            }
        )

    async def interrupt(self, task_id: str):
        """Interrupts the running query of the task, when its session is open."""
        session = self._sessions.get(task_id)
        if session is not None:
            await session.interrupt()


def _answer(result: RunResult) -> WorkerAnswer:
    return JsonReply.parse(result.result or "", WorkerAnswer)
