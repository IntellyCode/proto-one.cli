"""The panel tools of a worker task and of System 1."""

from pathlib import Path
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.mac.tool_reply import text

if TYPE_CHECKING:
    from jarvis.people.owner_name import OwnerName
    from jarvis.sdk.read_check import ReadCheck
    from jarvis.show.show import Show

EMPTY_SCHEMA = {"type": "object", "properties": {}}
TASK_SCHEMA = {
    "type": "object",
    "properties": {
        "task_id": {
            "type": "string",
            "description": "The id of the task whose panel to show, K-...",
        }
    },
    "required": ["task_id"],
}
SHOW_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {
            "type": "string",
            "description": "A short title for the panel's title bar.",
        },
        "kind": {
            "type": "string",
            "enum": ["svg", "html", "stl"],
            "description": "The kind of `content`.",
        },
        "content": {
            "type": "string",
            "description": "The SVG, the whole self-contained HTML page laid out at 100% of "
            "the window's width and height, or the ASCII STL you wrote.",
        },
        "path": {
            "type": "string",
            "description": "The absolute path of a file you can read: .svg, .html, .htm, .png, "
            ".jpg, .jpeg, .gif, .pdf or .stl.",
        },
    },
    "required": ["title"],
}
SHOW_DESCRIPTION = (
    "Shows {owner} a drawing, a picture, a 3D part or a page in your panel, which floats over "
    "his screen while his keyboard stays with his work. Give `content` with `kind` for "
    "something you write, or `path` for a file you can read. Pages run offline, and the "
    "panel blocks every network load, so pages are self-contained: scripts, styles and data "
    "go inline, so plotting code goes inline in the page, or the plot goes in as SVG. A page "
    "fills 100% of the window's width and height, and the panel scales it with the window. Each "
    "call replaces what the panel holds and brings it front."
)
CLOSE_DESCRIPTION = (
    "Puts your panel away; its content stays, and `reopen_panel` shows it again."
)
REOPEN_DESCRIPTION = (
    "Shows your panel again where it was, its page started fresh, when {owner} or your lead "
    "asks to see it."
)
CLEAR_DESCRIPTION = "Empties and closes your panel; its content leaves."
MIND_REOPEN_DESCRIPTION = (
    "Shows a task's panel again where it was, its page started fresh, when {owner} asks to see "
    "what the task showed him."
)
MIND_CLOSE_DESCRIPTION = (
    "Puts a task's panel away when {owner} asks; its content stays for `reopen_panel`."
)


class ShowTools:
    """The panel tools: four for a worker task and two for System 1.

    `worker` binds `show`, `close_panel`, `reopen_panel` and `clear_panel` to one task's panel;
    `mind` returns `reopen_panel` and `close_panel`, which take the task id from the arguments.
    """

    def __init__(self, show: "Show", owner: "OwnerName"):
        self._show = show
        self._owner = owner

    def worker(self, task_id: str, label: str, check: "ReadCheck") -> list[SdkMcpTool[Any]]:
        """Returns the panel tools of the task `task_id`, shown under `label`."""

        async def show(args: dict[str, Any]) -> dict[str, Any]:
            return await self._show_entry(args, task_id, label, check)

        async def close_panel(args: dict[str, Any]) -> dict[str, Any]:
            return text(await self._show.hide(task_id))

        async def reopen_panel(args: dict[str, Any]) -> dict[str, Any]:
            return text(await self._show.reopen(task_id))

        async def clear_panel(args: dict[str, Any]) -> dict[str, Any]:
            return text(await self._show.clear(task_id))

        return [
            tool("show", SHOW_DESCRIPTION.format(owner=self._owner.label), SHOW_SCHEMA)(show),
            tool("close_panel", CLOSE_DESCRIPTION, EMPTY_SCHEMA)(close_panel),
            tool("reopen_panel", REOPEN_DESCRIPTION.format(owner=self._owner.label), EMPTY_SCHEMA)(
                reopen_panel
            ),
            tool("clear_panel", CLEAR_DESCRIPTION, EMPTY_SCHEMA)(clear_panel),
        ]

    def mind(self) -> list[SdkMcpTool[Any]]:
        """Returns System 1's `reopen_panel` and `close_panel`, which take a task id."""

        async def reopen_panel(args: dict[str, Any]) -> dict[str, Any]:
            return text(await self._show.reopen(args["task_id"]))

        async def close_panel(args: dict[str, Any]) -> dict[str, Any]:
            return text(await self._show.hide(args["task_id"]))

        return [
            tool(
                "reopen_panel",
                MIND_REOPEN_DESCRIPTION.format(owner=self._owner.label),
                TASK_SCHEMA,
            )(reopen_panel),
            tool(
                "close_panel",
                MIND_CLOSE_DESCRIPTION.format(owner=self._owner.label),
                TASK_SCHEMA,
            )(close_panel),
        ]

    async def _show_entry(
        self,
        args: dict[str, Any],
        task_id: str,
        label: str,
        check: "ReadCheck",
    ) -> dict[str, Any]:
        content = args.get("content")
        path = args.get("path")
        title = args["title"]
        if (content is None) == (path is None):
            return text("Give `content` with `kind`, or `path`, one of them.")
        if content is not None:
            kind = args.get("kind")
            if kind is None:
                return text("Give `kind` with `content`: svg, html or stl.")
            return text(await self._show.show_content(task_id, label, title, kind, content))
        file = Path(path).expanduser()
        if not file.is_absolute():
            return text("Give the file's absolute path.")
        reason = await check.reason(str(file))
        if reason:
            return text(f"{reason}; the panel shows files you can read.")
        if not file.is_file():
            return text(f"{file} is missing; give the path of a file that exists.")
        return text(await self._show.show_file(task_id, label, title, file))
