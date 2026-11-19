from pathlib import Path

from pydantic import BaseModel


class OwnerSkill(BaseModel):
    """One skill of the owner: its folder name, description, text and folder.

    `name` is the folder name, the name the Skill tool takes. `description` is the front matter
    `description` on one line, and `text` the `SKILL.md` body after the front matter.
    """

    name: str
    description: str
    text: str
    folder: Path
