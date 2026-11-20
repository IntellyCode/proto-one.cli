from pathlib import Path

from pydantic import BaseModel


class Skill(BaseModel):
    """One skill: its folder name, description, text and folder.

    `name` is the folder name, the name the Skill tool takes. `description` is the front matter
    `description` on one line, and `text` the `SKILL.md` body after the front matter. `learned`
    is True for a skill Jarvis wrote and False for one of the owner's.
    """

    name: str
    description: str
    text: str
    folder: Path
    learned: bool
