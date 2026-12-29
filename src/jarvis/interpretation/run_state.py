from typing import Literal

from pydantic import BaseModel

from jarvis.interpretation.subject import Subject

Stand = Literal["waiting", "working", "written", "rewritten", "dropped", "failed"]
"""Where a subject stands: `rewritten` is written over an earlier interpretation, and `dropped`
is one whose interpretation the owner closed."""


class RunState(BaseModel):
    """What one interpretation run has done so far.

    Args:
        subjects: The subjects the finder handed on, in the order it handed them on.
        stands: Where each subject stands, by name, in the order of its latest change.
        finding: Whether subjects are still being looked for.
        skipped: Whether the run opened no session, there being nothing new from the owner.
        search_failed: Whether the finder's session failed, so subjects may be missing.
        usage_stopped: Whether spent Claude usage stopped the run.
    """

    subjects: list[Subject] = []
    stands: dict[str, Stand] = {}
    finding: bool = True
    skipped: bool = False
    search_failed: bool = False
    usage_stopped: bool = False

    def put(self, name: str, stand: Stand):
        """Sets where the subject `name` stands."""
        self.stands.pop(name, None)
        self.stands[name] = stand

    def named(self, stand: Stand) -> list[str]:
        """Returns the names of the subjects at `stand`, in the order they were handed on."""
        return [subject.name for subject in self.subjects if self.stands[subject.name] == stand]

    @property
    def written(self) -> list[str]:
        """Returns the names of the interpretations written, in the order their sessions ended."""
        return [name for name, stand in self.stands.items() if stand in ("written", "rewritten")]

    @property
    def settled(self) -> set[str]:
        """Returns the names of the subjects that need no further session."""
        return {*self.written, *self.named("dropped")}

    @property
    def failed(self) -> list[str]:
        """Returns the names of the subjects with no interpretation that still need one."""
        settled = self.settled
        return [subject.name for subject in self.subjects if subject.name not in settled]
