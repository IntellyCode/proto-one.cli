from pydantic import BaseModel

from jarvis.contracts.literals import AgentStatus, Effort
from jarvis.contracts.records.agent_question import AgentQuestion


class AgentRecord(BaseModel):
    """One agent as the store keeps it: Jarvis's Claude Code session on one task.

    `agent_id` is a 32-character hex id; its first 8 characters and its `name` also name the
    agent. `session_id` is the Claude Code session the agent resumes from, None until the session
    reports it. `report` is the final text of the agent's latest finished query, `questions` every
    question it asked, and `error` the reason of a `failed` status. An `idle` agent finished its
    query and closed its process; `session_id` resumes it.
    """

    agent_id: str
    name: str
    task: str
    model: str
    effort: Effort
    status: AgentStatus
    started_ts: float
    ended_ts: float | None = None
    session_id: str | None = None
    conversation_id: str | None = None
    report: str | None = None
    questions: list[AgentQuestion] = []
    error: str | None = None

    @property
    def short_id(self) -> str:
        """The first 8 characters of the agent id."""
        return self.agent_id[:8]

    @property
    def live(self) -> bool:
        """Whether the agent's Claude Code process runs."""
        return self.status in ("starting", "running")
