from pydantic import BaseModel


class RuleCitation(BaseModel):
    """The evidence one line of a drafted skill text rests on.

    `rule` is the line as written. An owner citation holds `task` and `quote`, the owner's own
    words in that task; a task citation holds `tasks` alone, the tasks that each show the same
    way of working.
    """

    rule: str
    task: str = ""
    quote: str = ""
    tasks: list[str] = []
