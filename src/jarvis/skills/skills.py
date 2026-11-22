import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

from jarvis.people.owner_name import OwnerName
from jarvis.skills.prompt_value import clip
from jarvis.skills.skill import Skill
from jarvis.skills.skill_source import SkillSource

MENU_DESCRIPTION_CHARS = 200
REFRESH_S = 60.0


class Skills:
    """The owner's skills: the `skills` folder of his Claude Code plugin root `owner_root`.

    The folder holds `<name>/SKILL.md` folders. `menu` is the session prompt section that lists
    them, `admit` resolves the names a task carries, `section` is the worker system prompt
    section that carries the chosen skills' text, and `plugins` lists the plugin root a session
    loads. All of them read a cached list of the skills, which `refresh` reads again off the
    event loop and `run` refreshes every `REFRESH_S` seconds; the list starts empty and fills
    at the first refresh. Without an `owner_root` the list stays empty.
    """

    def __init__(
        self,
        owner_root: Path | None,
        owner: OwnerName,
        menu_max: int,
        uses: Callable[[], Awaitable[dict[str, float]]],
    ):
        self._owner_root = owner_root
        self._owned = None if owner_root is None else SkillSource(owner_root / "skills")
        self._owner = owner
        self._menu_max = menu_max
        self._uses = uses
        self._recent: dict[str, float] = {}
        self._owner_skills: list[Skill] = []

    async def refresh(self):
        """Reads the skill folder off the event loop, and each skill's latest task start."""
        if self._owned is not None:
            self._owner_skills = await asyncio.to_thread(self._owned.all)
        self._recent = await self._uses()

    async def run(self):
        """Refreshes the skills every `REFRESH_S` seconds, forever."""
        while True:
            await self.refresh()
            await asyncio.sleep(REFRESH_S)

    def menu(self) -> str:
        """Returns the session prompt section `## My skills`.

        The list holds at most `menu_max` skills, most recently used first, one
        `- <name>: <description>` line each, and ends with a line counting the rest. Without an
        owner plugin the section says that no skills folder is configured.
        """
        lines = [
            "## My skills",
            "Name skills in `skills` when I start a task; a worker runs any of them through "
            "its Skill tool.",
            "",
        ]
        if self._owned is None:
            lines.append("No skills folder is configured.")
            return "\n".join(lines)
        lines.append(f"{self._owner.label}'s skills, in {self._owned.root}:")
        ordered = sorted(
            self._owner_skills, key=lambda skill: (-self._recent.get(skill.name, 0.0), skill.name)
        )
        if not ordered:
            lines.append("None found.")
            return "\n".join(lines)
        lines.extend(
            f"- {skill.name}: {clip(skill.description, MENU_DESCRIPTION_CHARS)}"
            for skill in ordered[: self._menu_max]
        )
        if len(ordered) > self._menu_max:
            lines.append(f"{len(ordered) - self._menu_max} more.")
        return "\n".join(lines)

    def admit(self, names: list[str]) -> tuple[list[str], str | None]:
        """Returns the known names in order without duplicates, and the line naming the unknown."""
        known = self._by_name()
        unique = list(dict.fromkeys(names))
        unknown = [name for name in unique if name not in known]
        admitted = [name for name in unique if name in known]
        if not unknown:
            return admitted, None
        return admitted, f"No skill is called {', '.join(unknown)}; the task runs without them."

    def section(self, names: list[str]) -> str:
        """Returns one `## Your skill: <name>` block per known name, in order."""
        known = self._by_name()
        blocks = [
            f"## Your skill: {name}\n{known[name].text}"
            for name in dict.fromkeys(names)
            if name in known
        ]
        return "\n\n".join(blocks)

    def plugins(self) -> list[Path]:
        """Returns the owner's plugin root when it exists."""
        if self._owner_root is not None and self._owner_root.is_dir():
            return [self._owner_root]
        return []

    def _by_name(self) -> dict[str, Skill]:
        """Returns the owner's skills by name."""
        return {skill.name: skill for skill in self._owner_skills}
