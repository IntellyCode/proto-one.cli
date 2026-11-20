from collections.abc import Callable
from pathlib import Path

from loguru import logger
from pydantic import BaseModel

from jarvis.contracts.literals import Effort, Role
from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sdk.run_result import RunResult


class OneShot:
    """One question to `role` in a fresh session, its reply parsed into a model.

    Each `ask` and `text` calls `system_prompt` for the system prompt file and runs one
    `ClaudeGateway.ask_once` in `cwd` at `effort` under the cap `max_budget_usd`.

    Args:
        gateway: The Claude gateway.
        role: The role the query runs and is metered under.
        system_prompt: Returns the absolute path of the system prompt file, rendered at the call.
        cwd: The absolute working directory of the session.
        max_budget_usd: The USD cap of the session.
        effort: The effort level of the session.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        role: Role,
        system_prompt: Callable[[], Path],
        cwd: Path,
        max_budget_usd: float | None,
        effort: Effort,
    ) -> None:
        self._gateway = gateway
        self._role = role
        self._system_prompt = system_prompt
        self._cwd = cwd
        self._max_budget_usd = max_budget_usd
        self._effort = effort

    async def ask[T: BaseModel](
        self, prompt: str, reply: type[T], job_id: str
    ) -> tuple[T, RunResult]:
        """Asks `prompt` and returns the reply parsed into `reply` and the run's result.

        A reply that fails to parse gets one follow-up message in the same session carrying the
        validation error; the corrected reply is parsed.

        Args:
            prompt: The question sent to the session.
            reply: The pydantic model the reply's JSON object describes.
            job_id: The job the session's runs are metered under.

        Returns:
            The parsed reply and the run's result.

        Raises:
            ValueError: When `JsonReply.parse` finds no valid object in the corrected reply.
        """
        self._cwd.mkdir(parents=True, exist_ok=True)
        session = await self._gateway.open(
            self._role,
            self._effort,
            job_id,
            system_prompt=self._system_prompt(),
            cwd=self._cwd,
            max_budget_usd=self._max_budget_usd,
        )
        try:
            text, result = await session.text(prompt)
            try:
                return JsonReply.parse(text, reply), result
            except ValueError as error:
                logger.warning("Reply of {} failed its schema; asking once more: {}", job_id, error)
                text, result = await session.text(
                    f"The reply failed validation:\n{error}\n"
                    "Send the reply again in the required format."
                )
                return JsonReply.parse(text, reply), result
        finally:
            await session.close()

    async def text(self, prompt: str, job_id: str) -> tuple[str, RunResult]:
        """Asks `prompt` and returns the reply's text and the run's result.

        Args:
            prompt: The question sent to the session.
            job_id: The job the session's runs are metered under.

        Returns:
            The reply's text and the run's result.
        """
        return await self._gateway.ask_once(
            self._role,
            prompt,
            self._system_prompt(),
            self._cwd,
            self._max_budget_usd,
            effort=self._effort,
            job_id=job_id,
        )
