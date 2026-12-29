from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from jarvis.contracts.literals import Effort, Role
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_message import SdkMessage
from jarvis.sdk.usage_paused_error import UsagePausedError
from tests.fakes.fake_sdk_session import FakeSdkSession, Hold, RunTool


class FakeClaudeGateway:
    """Stand-in for `ClaudeGateway` that opens scripted `FakeSdkSession`s per role.

    `script(role, ...)` queues one session for `role`; each opening takes the next queued
    session, records its arguments in `opens` and the session in `sessions`. While `available`
    is False, every opening raises `UsagePausedError` with `refusal`.
    """

    def __init__(self):
        self._scripts: defaultdict[Role, deque[list[list[SdkMessage | Hold | RunTool]]]] = (
            defaultdict(deque)
        )
        self.opens: list[dict[str, Any]] = []
        self.sessions: list[FakeSdkSession] = []
        self.available = True
        self.usage = None
        self.refusal = "Claude usage is spent."

    def script(self, role: Role, *asks: list[SdkMessage | Hold | RunTool]) -> None:
        """Queues one session for `role` that answers its `ask()` calls with `asks` in order."""
        self._scripts[role].append(list(asks))

    async def open_mind(self, job_id: str, **options: Any) -> FakeSdkSession:
        """Records the arguments and returns the next scripted `responder` session."""
        return self._open("responder", job_id, options)

    async def ask_once(
        self,
        role: Role,
        prompt: str,
        system_prompt: Path,
        cwd: Path,
        max_budget_usd: float,
        *,
        effort: Effort,
        job_id: str,
    ) -> tuple[str, RunResult]:
        """Runs one scripted query and closes its session whatever the outcome."""
        cwd.mkdir(parents=True, exist_ok=True)
        options = {
            "effort": effort,
            "system_prompt": system_prompt,
            "cwd": cwd,
            "max_budget_usd": max_budget_usd,
        }
        session = self._open(role, job_id, options)
        try:
            return await session.text(prompt)
        finally:
            await session.close()

    def _open(self, role: Role, job_id: str, options: dict[str, Any]) -> FakeSdkSession:
        if not self.available:
            raise UsagePausedError(self.refusal)
        self.opens.append({"role": role, "job_id": job_id, **options})
        session = FakeSdkSession(self._scripts[role].popleft())
        self.sessions.append(session)
        return session
