import asyncio
from pathlib import Path

from jarvis.owner_skills.owner_skill import OwnerSkill
from jarvis.owner_skills.skill_folder import SkillFolder
from jarvis.people.owner_name import OwnerName
from jarvis.worker_types.prompt_value import clip
from jarvis.worker_types.worker_types import MENU_WHEN_CHARS

REFRESH_S = 60.0


class OwnerSkills:
    """The owner's skills: System 1's menu and the worker's section, read from his plugin.

    `plugin_dir` is the owner's Claude Code plugin root; its `skills` folder holds the skills,
    and the prompts name that folder by its resolved path. `menu` is the session prompt section
    that lists the skills, `section` the worker system prompt section that carries the chosen
    skills' text, and `admit` the chosen names that exist with the line its starter reads. All
    three read a cached list of the skills, which `refresh` reads again off the event loop and
    `run` refreshes every `REFRESH_S` seconds. The list starts empty and fills at the first
    refresh.
    """

    def __init__(self, plugin_dir: Path, owner: OwnerName):
        self._skills_dir = (plugin_dir / "skills").resolve()
        self._owner = owner
        self._folder = SkillFolder(self._skills_dir)
        self._skills: list[OwnerSkill] = []

    async def refresh(self):
        """Reads the skills folder off the event loop."""
        self._skills = await asyncio.to_thread(self._folder.all)

    async def run(self):
        """Refreshes the skills every `REFRESH_S` seconds, forever."""
        while True:
            await self.refresh()
            await asyncio.sleep(REFRESH_S)

    def menu(self) -> str:
        """Returns the session prompt section listing the skills, one line each."""
        if not self._skills:
            return f"## My skills\n{self._skills_dir} holds no skills yet."
        lines = [
            "## My skills",
            f"The skills {self._owner.label} writes for working with Claude, in "
            f"{self._skills_dir}; every worker runs them itself through its Skill tool, and "
            "naming one in `skills` when I start a task puts its text in the worker's "
            "instructions from the start.",
        ]
        lines.extend(
            f"- {skill.name}: {clip(skill.description, MENU_WHEN_CHARS)}" for skill in self._skills
        )
        return "\n".join(lines)

    def admit(self, names: list[str]) -> tuple[list[str], str | None]:
        """Returns the known names in order without duplicates, and the line naming the unknown."""
        known = {skill.name for skill in self._skills}
        admitted = [name for name in dict.fromkeys(names) if name in known]
        unknown = [name for name in dict.fromkeys(names) if name not in known]
        if not unknown:
            return admitted, None
        return admitted, f"No skill is called {', '.join(unknown)}; the task runs without them."

    def section(self, names: list[str]) -> str:
        """Returns the worker system prompt section: the skills folder and one block per name."""
        blocks = [
            "## Your skills\n"
            f"The skills {self._owner.label} writes for working with Claude live in "
            f"{self._skills_dir}; your Skill tool runs one by name, and the files a skill names "
            "sit in its folder there."
        ]
        by_name = {skill.name: skill for skill in self._skills}
        blocks.extend(
            f"## Your skill: {name}\n{by_name[name].text}" for name in names if name in by_name
        )
        return "\n\n".join(blocks)
