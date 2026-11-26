from pydantic import BaseModel


class InjectedReply(BaseModel):
    """The main-thread text of a turn the CLI ran on its own, such as a task notification's turn.

    `origin` is the kind of the turn's origin, `task-notification` for a finished background task.
    """

    text: str
    origin: str
