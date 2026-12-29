from pydantic import BaseModel

from jarvis.interpretation.subject import Subject


class RunOutcome(BaseModel):
    """What one interpretation run did.

    Args:
        subjects: The subjects the finder handed on, in the order it handed them on.
        written: The names of the essays written and still open or ready, in the order their
            sessions ended.
        rewritten: The names in `written` that had an earlier essay.
        failed: The names of the subjects whose sessions failed to write one.
        skipped: Whether the run opened no session, there being nothing new from the owner.
        search_failed: Whether the finder's session failed, so subjects may be missing.
        usage_stopped: Whether spent Claude usage stopped the run.
    """

    subjects: list[Subject] = []
    written: list[str] = []
    rewritten: list[str] = []
    failed: list[str] = []
    skipped: bool = False
    search_failed: bool = False
    usage_stopped: bool = False
