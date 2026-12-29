from pydantic import BaseModel

from jarvis.contracts.literals import AgentStatus, Effort
from jarvis.contracts.records.agent_mail import AgentMail
from jarvis.contracts.records.agent_question import AgentQuestion


class AgentRecord(BaseModel):
    """One agent as the store keeps it: Jarvis's Claude Code session on one task.

    `agent_id` is a 32-character hex id; its first 8 characters and its `name` also name the
    agent. `session_id` is the Claude Code session the agent resumes from, None until the session
    reports it. `report` is the final text of the agent's latest finished query, `questions` every
    question it asked, `inbox` the messages its session has yet to take, and `error` the reason of
    a `failed` status. An `idle` agent finished its
    query and closed its process; `session_id` resumes it. `core` is the core the agent holds, held
    while the agent runs and until `agents.keep_s` seconds after it finishes; an agent without a
    core is recent.
    `title` is a few words in the owner's terms on what the agent is for; `heading` is the title,
    or the humanised name for a record without one. `label` reads `Core N` for an agent with a
    core and the heading for a recent one.
    """

    agent_id: str
    name: str
    core: int | None = None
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
    inbox: list[AgentMail] = []
    error: str | None = None
    title: str = ""

    @property
    def label(self) -> str:
        """The agent's display name: `Core N`, or its heading while it is recent."""
        return self.heading if self.core is None else f"Core {self.core}"

    @property
    def heading(self) -> str:
        """The agent's title; a record without one reads its name with spaces and a capital."""
        if self.title:
            return self.title
        words = self.name.replace("_", " ").replace("-", " ").strip()
        return words[:1].upper() + words[1:]

    @property
    def short_id(self) -> str:
        """The first 8 characters of the agent id."""
        return self.agent_id[:8]

    @property
    def live(self) -> bool:
        """Whether the agent's Claude Code process runs."""
        return self.status in ("starting", "running")
