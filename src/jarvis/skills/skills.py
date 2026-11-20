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
    """The skills of two plugin roots: `learned_root` holds Jarvis's, `owner_root` the owner's.

    Each root is a Claude Code plugin whose `skills` folder holds `<name>/SKILL.md` folders.
    `menu` is the session prompt section that lists both kinds, `admit` resolves the names a
    task carries, `section` is the worker system prompt section that carries the chosen skills'
    text, and `plugins` lists the plugin roots a session loads. All of them read a cached list
    of the skills, which `refresh` reads again off the event loop and `run` refreshes every
    `REFRESH_S` seconds; the list starts empty and fills at the first refresh. When a name
    stands in both sources, the owner's skill answers to it.
    """

    def __init__(
        self,
        learned_root: Path,
        owner_root: Path | None,
        owner: OwnerName,
        name: str,
        menu_max: int,
        uses: Callable[[], Awaitable[dict[str, float]]],
    ):
        self._learned_root = learned_root
        self._owner_root = owner_root
        self._learned = SkillSource(learned_root / "skills", writable=True)
        self._owned = None if owner_root is None else SkillSource(owner_root / "skills", False)
        self._owner = owner
        self._name = name
        self._menu_max = menu_max
        self._uses = uses
        self._recent: dict[str, float] = {}
        self._learned_skills: list[Skill] = []
        self._owner_skills: list[Skill] = []

    async def refresh(self):
        """Reads both skill folders off the event loop, and each skill's latest task start."""
        self._learned_skills = await asyncio.to_thread(self._learned.all)
        if self._owned is not None:
            self._owner_skills = await asyncio.to_thread(self._owned.all)
        self._recent = await self._uses()

    async def run(self):
        """Refreshes the skills every `REFRESH_S` seconds, forever."""
        while True:
            await self.refresh()
            await asyncio.sleep(REFRESH_S)

    def owner_names(self) -> set[str]:
        """Returns the names of the owner's skills."""
        return {skill.name for skill in self._owner_skills}

    def owner_menu(self) -> str:
        """Returns the owner's skills as `Owner skills:` and one `name: description` line each."""
        if not self._owner_skills:
            return ""
        lines = [f"- {s.name}: {clip(s.description, 200)}" for s in self._owner_skills]
        head = "Owner skills (read only; learned skills cover what these leave open):"
        return "\n".join([head, *lines])

    def menu(self) -> str:
        """Returns the session prompt section `## My skills` with one part per kind.

        Each part lists at most `menu_max` skills, most recently used first, one
        `- <name>: <description>` line each, and ends with a line counting the rest. The owner's
        part appears when an owner plugin is configured.
        """
        label = self._owner.label
        lines = [
            "## My skills",
            "Name skills in `skills` when I start a task; a worker runs any of them through "
            "its Skill tool.",
            "",
            f"Learned from {label}'s work, in {self._learned.root}:",
        ]
        lines.extend(self._part(self._learned_skills, "None yet."))
        if self._owned is not None:
            lines.extend(["", f"{label}'s skills, in {self._owned.root}:"])
            lines.extend(self._part(self._owner_skills, "None found."))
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
        """Returns one `## Your skill: <name>` block per known name, in order.

        A learned skill's `{owner}` and `{name}` placeholders fill by plain string replacement,
        and every other brace stays as written.
        """
        known = self._by_name()
        blocks = []
        for name in dict.fromkeys(names):
            if name not in known:
                continue
            skill = known[name]
            body = skill.text
            if skill.learned:
                body = body.replace("{owner}", self._owner.label).replace("{name}", self._name)
            blocks.append(f"## Your skill: {name}\n{body}")
        return "\n\n".join(blocks)

    def plugins(self) -> list[Path]:
        """Returns the plugin roots that exist: the learned root, then the owner's."""
        roots = [self._learned_root, self._owner_root]
        return [root for root in roots if root is not None and root.is_dir()]

    def _by_name(self) -> dict[str, Skill]:
        """Returns every skill by name; the owner's skill holds a name both sources carry."""
        return {skill.name: skill for skill in self._learned_skills + self._owner_skills}

    def _part(self, skills: list[Skill], empty: str) -> list[str]:
        """Returns the lines of one menu part: the newest `menu_max` skills and the rest's count."""
        if not skills:
            return [empty]
        ordered = sorted(skills, key=lambda skill: (-self._recent.get(skill.name, 0.0), skill.name))
        lines = [
            f"- {skill.name}: {clip(skill.description, MENU_DESCRIPTION_CHARS)}"
            for skill in ordered[: self._menu_max]
        ]
        if len(ordered) > self._menu_max:
            lines.append(f"{len(ordered) - self._menu_max} more.")
        return lines
