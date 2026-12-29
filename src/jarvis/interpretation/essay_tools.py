from pydantic import Field

from jarvis.notes import EssayDraft, Outcome
from jarvis.tools import Act, Args, Tool


class SaveEssay(Args):
    """The arguments of `save_essay`."""

    title: str = Field(min_length=1, description="The title, one line, in the owner's words.")
    summary: str = Field(min_length=1, description="A summary of a few sentences.")
    waits_for_owner: bool = Field(description="Whether something is still the owner's to say.")
    essay: str = Field(min_length=1, description="The whole essay, as prose.")


class EditEssay(Args):
    """The arguments of `edit_essay`."""

    old_text: str = Field(
        min_length=1,
        description="The passage to replace, exactly as saved, long enough to occur once.",
    )
    new_text: str = Field(description="The text that takes its place.")


class EssayTools:
    """The tools `save_essay` and `edit_essay` of one interpreter, bound to its essay.

    `saved` is whether a save of this session went through.

    Args:
        draft: The draft of the session's essay.
    """

    def __init__(self, draft: EssayDraft):
        self._draft = draft
        self.saved = False

    @property
    def tools(self) -> list[Tool]:
        """Returns a fresh list holding the two tools."""
        return [
            Tool(
                "save_essay",
                "Saves your essay whole, with its title, its summary and whether something is "
                "still to be said. A second save replaces the essay. When the owner has written "
                "into the essay in the meantime, the answer gives his changes and nothing is "
                "saved; save again, with what he wrote taken in.",
                SaveEssay,
                Act.LOOK,
                self._save,
            ),
            Tool(
                "edit_essay",
                "Replaces one passage of the essay you saved, its title and summary included.",
                EditEssay,
                Act.LOOK,
                self._edit,
            ),
        ]

    async def _save(self, args: SaveEssay) -> str:
        outcome = self._draft.save(args.title, args.summary, args.waits_for_owner, args.essay)
        self.saved = self.saved or outcome.done
        return _told(outcome)

    async def _edit(self, args: EditEssay) -> str:
        return _told(self._draft.edit(args.old_text, args.new_text))


def _told(outcome: Outcome) -> str:
    """Returns the sentence of a write, raised as a `ValueError` when the write was refused."""
    if not outcome.done:
        raise ValueError(outcome.sentence)
    return outcome.sentence
