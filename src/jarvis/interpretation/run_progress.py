from pydantic import BaseModel


class RunProgress(BaseModel):
    """Where the subjects of one interpretation run stand.

    Args:
        finding: Whether subjects are still being looked for.
        written: The names of the essays written and still open or ready.
        working: The names of the subjects being thought through.
        waiting: The names of the subjects that wait for their session.
        missing: The names of the subjects whose sessions are over with no essay.
    """

    finding: bool = True
    written: list[str] = []
    working: list[str] = []
    waiting: list[str] = []
    missing: list[str] = []
