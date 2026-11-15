import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

from jarvis.people.owner_name import OwnerName
from jarvis.worker_types.worker_type import WorkerType
from jarvis.worker_types.worker_type_store import WorkerTypeStore

WORKER_TYPES_SCHEMA = {
    "type": "object",
    "properties": {
        "type": {
            "type": "string",
            "description": "The slug of one worker type to show whole.",
        },
    },
}

RETIRE_WORKER_TYPE_SCHEMA = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "description": "The slug of the worker type."},
        "reason": {"type": "string", "description": "His reason, in a few words."},
    },
    "required": ["type", "reason"],
}

RESTORE_WORKER_TYPE_SCHEMA = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "description": "The slug of the worker type."},
    },
    "required": ["type"],
}

READ_ONLY = ToolAnnotations(readOnlyHint=True)


class WorkerTypeTools:
    """System 1's tools on the worker types.

    `worker_types` lists them or shows one whole, and `retire_worker_type` and
    `restore_worker_type` set one aside and bring it back on the owner's own word.
    `refresh` reads the types again after a retire or a restore.
    """

    def __init__(
        self,
        store: WorkerTypeStore,
        owner: OwnerName,
        check: Callable[[], Awaitable[bool]],
        zone: ZoneInfo | None,
        refresh: Callable[[], Awaitable[None]],
    ):
        self._store = store
        self._owner = owner
        self._check = check
        self._zone = zone
        self._refresh = refresh

    @property
    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding the three worker type tools."""
        owner = self._owner.label
        return [
            tool(
                "worker_types",
                f"Lists your worker types, the ways {owner} wants his repeating kinds of work "
                f"done, with the work each fits; with `type`, returns that type's whole skill "
                f"text. Use it when {owner} asks about them.",
                WORKER_TYPES_SCHEMA,
                READ_ONLY,
            )(self._types),
            tool(
                "retire_worker_type",
                f"Sets a worker type aside on {owner}'s own word, when he dislikes it or wants "
                "it gone: tasks start without it, the skill pass leaves its work untyped, and "
                "its folder stays for `restore_worker_type`.",
                RETIRE_WORKER_TYPE_SCHEMA,
            )(self._retire),
            tool(
                "restore_worker_type",
                f"Brings a retired worker type back on {owner}'s own word.",
                RESTORE_WORKER_TYPE_SCHEMA,
            )(self._restore),
        ]

    async def _types(self, args: dict[str, Any]) -> dict[str, Any]:
        slug = args.get("type")
        if slug:
            kind = await asyncio.to_thread(self._store.get, slug)
            if kind is None:
                return _text(
                    f"No readable worker type is called {slug}; worker_types lists every folder."
                )
            return _text(
                f"{slug}: {kind.name}, version {kind.version}{_retired(kind)}\n"
                f"When: {kind.when}\n\n{kind.skill}"
            )
        kinds, unreadable = await asyncio.to_thread(self._store.scan)
        if not kinds and not unreadable:
            return _text(
                f"You have no worker types yet; the skill pass makes them in {self._store.root} "
                "from work that repeats."
            )
        active = [kind for kind in kinds if not kind.retired]
        retired = [kind for kind in kinds if kind.retired]
        lines = [f"Your worker types, in {self._store.root}:"]
        lines.extend(self._line(kind) for kind in active + retired)
        lines.extend(f"- {slug}: unreadable ({error})" for slug, error in unreadable)
        return _text("\n".join(lines))

    async def _retire(self, args: dict[str, Any]) -> dict[str, Any]:
        if not await self._check():
            return _text(
                f"Retiring a worker type follows {self._owner.label}'s own word; this request "
                "came from another voice."
            )
        slug = args["type"]
        reason = args["reason"].strip() or "retired by the owner"
        if not await asyncio.to_thread(self._store.retire, slug, reason):
            return _text(f"No active worker type is called {slug}.")
        await self._refresh()
        return _text(
            f"Retired {slug}; tasks start without it, and restore_worker_type brings it back."
        )

    async def _restore(self, args: dict[str, Any]) -> dict[str, Any]:
        if not await self._check():
            return _text(
                f"Restoring a worker type follows {self._owner.label}'s own word; this request "
                "came from another voice."
            )
        slug = args["type"]
        if not await asyncio.to_thread(self._store.restore, slug):
            return _text(f"No retired worker type is called {slug}.")
        await self._refresh()
        return _text(f"Restored {slug}; tasks may name it again.")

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


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}
