import datetime
from typing import Literal

from pydantic import BaseModel

from jarvis.notes.thread_folder import SUMMARY, section_body


class Essay(BaseModel):
    """One essay of the interpretations folder.

    `written` is the save time of the latest version, or the file's modification time while no
    version exists. `written_into` says whether the owner's own words stand in a file of this name.
    `his_changes` holds them as marked text, `[+ added +]` and `[- removed -]`, each change with its
    surroundings; `Essays.find` fills it, and it is empty in an index entry.

    Args:
        name: The kebab-case name, which is the file's stem.
        folder: The folder the essay stands in.
        title: The first line of the file.
        text: The whole file.
        written: The local time of the latest save.
        written_into: Whether the owner wrote into the essay.
        his_changes: The owner's changes, one line per change.
    """

    name: str
    folder: Literal["open", "ready", "closed"]
    title: str
    text: str
    written: datetime.datetime
    written_into: bool
    his_changes: str = ""

    @property
    def summary(self) -> str:
        """Returns the body of the `## Summary` section, or an empty string when it is absent."""
        return section_body(self.text, SUMMARY) or ""
