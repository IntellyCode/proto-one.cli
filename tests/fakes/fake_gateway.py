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

    `script(role, ...)` queues one session for `role`; each `open(role, ...)` takes the next
    queued session, records its arguments in `opens` and the session in `sessions`. Roles in
    `denied` fail the budget check. While `available` is False, `allows` is False and `open`
    raises `UsagePausedError` with `refusal`.
    """

    def __init__(self):
        self._scripts: defaultdict[
            Role, deque[list[list[SdkMessage | Hold | RunTool]]]
        ] = defaultdict(deque)
        self.opens: list[dict[str, Any]] = []
        self.sessions: list[FakeSdkSession] = []
        self.denied: set[Role] = set()
        self.available = True
        self.usage = None
        self.refusal = "Claude usage is spent."

    def script(self, role: Role, *asks: list[SdkMessage | Hold | RunTool]) -> None:
        """Queues one session for `role` that answers its `ask()` calls with `asks` in order."""
        self._scripts[role].append(list(asks))

    async def open(
        self, role: Role, effort: Effort, job_id: str, **option_kwargs: Any
    ) -> FakeSdkSession:
        """Records the arguments and returns the next scripted session of `role`."""
        if not self.available:
            raise UsagePausedError(self.refusal)
        self.opens.append({"role": role, "effort": effort, "job_id": job_id, **option_kwargs})
        session = FakeSdkSession(self._scripts[role].popleft())
        self.sessions.append(session)
        return session

    async def ask_once(
        self,
        role: Role,
        prompt: str,
        system_prompt: Path,
        cwd: Path,
        max_budget_usd: float | None,
        *,
        effort: Effort,
        job_id: str,
        **option_kwargs: Any,
    ) -> tuple[str, RunResult]:
        """Runs one scripted query and closes its session whatever the outcome."""
        cwd.mkdir(parents=True, exist_ok=True)
        session = None
        try:
            session = await self.open(
                role,
                effort,
                job_id,
                system_prompt=system_prompt,
                cwd=cwd,
                max_turns=1,
                max_budget_usd=max_budget_usd,
                **option_kwargs,
            )
            return await session.text(prompt)
        finally:
            if session is not None:
                await session.close()

    async def allows(self, *roles: Role) -> bool:
        """Returns whether usage is available and every role is absent from `denied`."""
        return self.available and all(role not in self.denied for role in roles)

    async def spent_today(self) -> float:
        """Returns the USD spent today across every role."""
        return 0.0
