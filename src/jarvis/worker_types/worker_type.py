import re

from pydantic import AliasChoices, BaseModel, Field

SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SECTION_LEAD = (
    "This task is a kind of work {owner} asks for again and again; this is how he wants it "
    "done, learned from his corrections."
)


class WorkerType(BaseModel):
    """One worker type: a kind of work the owner asks for again and again, and how he wants it done.

    `slug` is the type's folder name; `name` and `when` come from the front matter of its
    `SKILL.md`, with `description` read as `when`; `skill` is the text after the front matter.
    `version` counts the skill pass's revisions from 1, `updated_ts` is the time of the latest
    one (0 for a type written by hand), `tasks` lists the tasks the type was first drawn from,
    and `retired` holds the owner's reason while the folder stands under `.retired`, empty while
    active.
    """

    slug: str
    name: str
    when: str = Field(validation_alias=AliasChoices("when", "description"))
    version: int = 1
    updated_ts: float = 0.0
    tasks: list[str] = []
    retired: str = ""
    skill: str

    def section(self, owner: str, name: str) -> str:
        """Returns the worker system prompt section of this type.

        Its `{owner}` and `{name}` placeholders fill by plain string replacement, and every
        other brace stays as written.
        """
        text = f"## Your way of working: {self.name}\n{SECTION_LEAD}\n\n{self.skill}"
        return text.replace("{owner}", owner).replace("{name}", name)
