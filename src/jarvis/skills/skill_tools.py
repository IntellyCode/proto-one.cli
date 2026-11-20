import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.people.owner_name import OwnerName
from jarvis.sdk.tool_reply import READ_ONLY, text
from jarvis.skills.learned_skill_store import LearnedSkillStore
from jarvis.skills.worker_type import WorkerType

SKILLS_SCHEMA = {
    "type": "object",
    "properties": {
        "skill": {
            "type": "string",
            "description": "The name of one learned skill to show whole.",
        },
    },
}

RETIRE_SKILL_SCHEMA = {
    "type": "object",
    "properties": {
        "skill": {"type": "string", "description": "The name of the learned skill."},
        "reason": {"type": "string", "description": "His reason, in a few words."},
    },
    "required": ["skill", "reason"],
}

RESTORE_SKILL_SCHEMA = {
    "type": "object",
    "properties": {
        "skill": {"type": "string", "description": "The name of the learned skill."},
    },
    "required": ["skill"],
}


class SkillTools:
    """System 1's tools on the learned skills.

    `skills` lists them or shows one whole, and `retire_skill` and `restore_skill` set one
    aside and bring it back on the owner's own word. `refresh` reads the skills again after a
    retire or a restore, and `owner_names` returns the names of the owner's skills, which stay
    in his folder.
    """

    def __init__(
        self,
        store: LearnedSkillStore,
        owner: OwnerName,
        check: Callable[[], Awaitable[bool]],
        zone: ZoneInfo | None,
        refresh: Callable[[], Awaitable[None]],
        owner_names: Callable[[], set[str]],
    ):
        self._store = store
        self._owner = owner
        self._check = check
        self._zone = zone
        self._refresh = refresh
        self._owner_names = owner_names

    @property
    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding the three skill tools."""
        owner = self._owner.label
        return [
            tool(
                "skills",
                f"Lists your learned skills, the ways {owner} wants his repeating kinds of work "
                f"done, with the work each fits; with `skill`, returns that skill's whole "
                f"text. Use it when {owner} asks about them.",
                SKILLS_SCHEMA,
                READ_ONLY,
            )(self._skills),
            tool(
                "retire_skill",
                f"Sets a learned skill aside on {owner}'s own word, when he dislikes it or "
                "wants it gone: tasks start without it, the skill pass leaves its work "
                "unskilled, and its folder stays for `restore_skill`.",
                RETIRE_SKILL_SCHEMA,
            )(self._retire),
            tool(
                "restore_skill",
                f"Brings a retired learned skill back on {owner}'s own word.",
                RESTORE_SKILL_SCHEMA,
            )(self._restore),
        ]

    async def _skills(self, args: dict[str, Any]) -> dict[str, Any]:
        slug = args.get("skill")
        if slug:
            kind = await asyncio.to_thread(self._store.get, slug)
            if kind is None:
                return text(
                    f"No readable learned skill is called {slug}; skills lists every folder."
                )
            return text(
                f"{slug}: {kind.name}, version {kind.version}{_retired(kind)}\n"
                f"When: {kind.when}\n\n{kind.skill}"
            )
        kinds, unreadable = await asyncio.to_thread(self._store.scan)
        if not kinds and not unreadable:
            return text(
                f"You have no learned skills yet; the skill pass makes them in {self._store.root} "
                "from work that repeats."
            )
        active = [kind for kind in kinds if not kind.retired]
        retired = [kind for kind in kinds if kind.retired]
        lines = [f"Your learned skills, in {self._store.root}:"]
        lines.extend(self._line(kind) for kind in active + retired)
        lines.extend(f"- {slug}: unreadable ({error})" for slug, error in unreadable)
        return text("\n".join(lines))

    async def _retire(self, args: dict[str, Any]) -> dict[str, Any]:
        if not await self._check():
            return text(
                f"Retiring a skill follows {self._owner.label}'s own word; this request "
                "came from another voice."
            )
        slug = args["skill"]
        if slug in self._owner_names():
            return text(self._owned(slug))
        reason = args["reason"].strip() or "retired by the owner"
        if not await asyncio.to_thread(self._store.retire, slug, reason):
            return text(f"No active learned skill is called {slug}.")
        await self._refresh()
        return text(f"Retired {slug}; tasks start without it, and restore_skill brings it back.")

    async def _restore(self, args: dict[str, Any]) -> dict[str, Any]:
        if not await self._check():
            return text(
                f"Restoring a skill follows {self._owner.label}'s own word; this request "
                "came from another voice."
            )
        slug = args["skill"]
        if slug in self._owner_names():
            return text(self._owned(slug))
        if not await asyncio.to_thread(self._store.restore, slug):
            return text(f"No retired learned skill is called {slug}.")
        await self._refresh()
        return text(f"Restored {slug}; tasks may name it again.")

    def _owned(self, slug: str) -> str:
        return (
            f"{slug} is one of {self._owner.label}'s own skills, kept in his plugin folder; "
            "retire_skill and restore_skill act on the skills Jarvis learned."
        )

    def _line(self, kind: WorkerType) -> str:
        revised = (
            f", revised {datetime.fromtimestamp(kind.updated_ts, self._zone):%a %d %b %Y}"
            if kind.updated_ts
            else ""
        )
        return (
            f"- {kind.slug}: {kind.name}, version {kind.version}{revised}{_retired(kind)} "
            f"— {kind.when}"
        )


def _retired(kind: WorkerType) -> str:
    return f", retired: {kind.retired}" if kind.retired else ""
