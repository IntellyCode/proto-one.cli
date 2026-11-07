from collections import defaultdict, deque
from typing import Any

from jarvis.contracts.literals import Effort, Role
from jarvis.sdk.sdk_message import SdkMessage
from tests.fakes.fake_sdk_session import FakeSdkSession


class FakeClaudeGateway:
    """Stand-in for `ClaudeGateway` that opens scripted `FakeSdkSession`s per role.

    `script(role, ...)` queues one session for `role`; each `open(role, ...)` takes the next
    queued session, records its arguments in `opens` and the session in `sessions`. Roles in
    `denied` fail the budget check.
    """

    def __init__(self):
        self._scripts: defaultdict[Role, deque[list[list[SdkMessage]]]] = defaultdict(deque)
        self.opens: list[dict[str, Any]] = []
        self.sessions: list[FakeSdkSession] = []
        self.denied: set[Role] = set()

    def script(self, role: Role, *asks: list[SdkMessage]) -> None:
        """Queues one session for `role` that answers its `ask()` calls with `asks` in order."""
        self._scripts[role].append(list(asks))

    async def open(
        self, role: Role, effort: Effort, job_id: str, **option_kwargs: Any
    ) -> FakeSdkSession:
        """Records the arguments and returns the next scripted session of `role`."""
        self.opens.append({"role": role, "effort": effort, "job_id": job_id, **option_kwargs})
        session = FakeSdkSession(self._scripts[role].popleft())
        self.sessions.append(session)
        return session

    async def allows(self, role: Role) -> bool:
        """Returns whether `role` is absent from `denied`."""
        return role not in self.denied
