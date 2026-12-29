from pydantic import BaseModel

from jarvis.interpretation.subject import Subject


class RunOutcome(BaseModel):
    """What one interpretation run did.

    Args:
        subjects: The subjects the finder handed on, in the order it handed them on.
        written: The names of the essays written, in the order their sessions ended.
        failed: The names of the subjects handed on that got no essay.
        skipped: Whether the run opened no session, the owner having said nothing since the last.
        search_failed: Whether the finder's session failed, so subjects may be missing.
        usage_stopped: Whether spent Claude usage stopped the run.
    """

    subjects: list[Subject] = []
    written: list[str] = []
    failed: list[str] = []
    skipped: bool = False
    search_failed: bool = False
    usage_stopped: bool = False
