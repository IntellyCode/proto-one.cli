from pydantic import BaseModel, Field

from jarvis.contracts.literals import AgentSender


class AgentMail(BaseModel):
    """One message in an agent's inbox, kept until the agent's session takes it up.

    Args:
        sender: Who sent it.
        text: What it says.
        question_id: The question it answers, or None for a plain message.
        answer: The answer it carries to that question.
        handed: Whether the open session holds it; a new process reads it as unsent.
    """

    sender: AgentSender
    text: str
    question_id: str | None = None
    answer: str | None = None
    handed: bool = Field(default=False, exclude=True)
