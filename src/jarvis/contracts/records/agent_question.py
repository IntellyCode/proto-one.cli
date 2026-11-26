from pydantic import BaseModel


class AgentQuestion(BaseModel):
    """One question an agent put through `escalate`.

    `blocking` marks a question whose answer the agent waits for; `default` is the reversible
    choice the agent continues on otherwise. `answer` is None while the question is open.
    """

    question_id: str
    ts: float
    question: str
    blocking: bool
    default: str
    answer: str | None = None
    answered_ts: float | None = None
