from pydantic import Field

from jarvis.notes import InterpretationDraft
from jarvis.tools import Act, Args, Tool


class SaveInterpretation(Args):
    """The arguments of `save_interpretation`."""

    title: str = Field(min_length=1, description="The title, one line, in the owner's words.")
    summary: str = Field(min_length=1, description="A summary of a few sentences.")
    waits_for_owner: bool = Field(description="Whether something is still the owner's to say.")
    text: str = Field(min_length=1, description="The whole interpretation, as prose.")


class EditInterpretation(Args):
    """The arguments of `edit_interpretation`."""

    old_text: str = Field(
        min_length=1,
        description="The passage to replace, exactly as saved, long enough to occur once.",
    )
    new_text: str = Field(description="The text that takes its place.")


class InterpretationTools:
    """The two tools of one interpreter, `save_interpretation` and `edit_interpretation`.

    `saved` is whether a save of this session went through.

    Args:
        draft: The draft of the session's interpretation.
    """

    def __init__(self, draft: InterpretationDraft):
        self._draft = draft
        self.saved = False

    @property
    def tools(self) -> list[Tool]:
        """Returns a fresh list holding the two tools."""
        return [
            Tool(
                "save_interpretation",
                "Saves your interpretation whole, with its title, its summary and whether "
                "something is still to be said. A second save replaces the interpretation.",
                SaveInterpretation,
                Act.LOOK,
                self._save,
            ),
            Tool(
                "edit_interpretation",
                "Replaces one passage of the interpretation you saved, its title and summary "
                "included.",
                EditInterpretation,
                Act.LOOK,
                self._edit,
            ),
        ]

    async def _save(self, args: SaveInterpretation) -> str:
        said = self._draft.save(args.title, args.summary, args.waits_for_owner, args.text)
        self.saved = True
        return said

    async def _edit(self, args: EditInterpretation) -> str:
        return self._draft.edit(args.old_text, args.new_text)
