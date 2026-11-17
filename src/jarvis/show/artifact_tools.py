"""The artifact tools of a worker task: keep what a panel shows, list it, reopen it, export it."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from claude_agent_sdk import SdkMcpTool, tool
from loguru import logger

from jarvis.ids import new_id
from jarvis.sdk.tool_reply import text
from jarvis.show.artifact_export import ArtifactExport

if TYPE_CHECKING:
    from jarvis.config.show_config import ShowConfig
    from jarvis.people.owner_name import OwnerName
    from jarvis.sdk.read_check import ReadCheck
    from jarvis.show.artifact import Artifact
    from jarvis.show.artifact_store import ArtifactStore
    from jarvis.show.show import Show

TEXT = {".svg", ".html", ".htm", ".py", ".scad", ".txt", ".md", ".json", ".csv"}
SAVE_DESCRIPTION = (
    "Keeps what your panel shows, with the source files you name, as an artifact {owner} and "
    "every later task can find and reopen. Call it when your lead passes on {owner}'s ask to "
    "keep it."
)
LIST_DESCRIPTION = (
    "Lists the artifacts {owner} kept, newest first, or those whose title or description match "
    "`query`."
)
OPEN_DESCRIPTION = (
    "Shows a kept artifact in your panel and returns the text of its text files, so work "
    "continues where it stopped."
)
EXPORT_DESCRIPTION = (
    "Copies one file of a kept artifact into the folder {owner} names, as a new file beside his "
    "own; with `png`, an .svg file arrives as a PNG picture. The tool writes that one new file "
    "and keeps every existing file as it is."
)
EXPORT_SCHEMA = {
    "type": "object",
    "properties": {
        "artifact_id": {
            "type": "string",
            "description": "The id `list_artifacts` gave, AR-...",
        },
        "folder": {
            "type": "string",
            "description": "The absolute path of the existing folder the copy goes into.",
        },
        "file": {
            "type": "string",
            "description": "The artifact's file to copy, its main file when left out.",
        },
        "name": {
            "type": "string",
            "description": "The new file's name, the artifact file's own name when left out.",
        },
        "png": {
            "type": "boolean",
            "description": "Whether an .svg file arrives as a PNG picture.",
        },
    },
    "required": ["artifact_id", "folder"],
}
WAIT_LINE = (
    "Saving waits for {owner}'s own word in this conversation: call `save_artifact` once he asks "
    "to keep what the panel shows."
)
LIST_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "Words to match in titles and descriptions.",
        },
        "n": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100,
            "description": "How many, 20 when left out.",
        },
    },
}
OPEN_SCHEMA = {
    "type": "object",
    "properties": {
        "artifact_id": {
            "type": "string",
            "description": "The id `list_artifacts` gave, AR-...",
        }
    },
    "required": ["artifact_id"],
}


class ArtifactTools:
    """The artifact tools of a worker task over an `ArtifactStore` and its panel.

    `save_artifact` runs when `asks` reports the owner's word since the later of the task's
    latest show and its latest saved artifact, so each of his turns allows one save, and keeps up
    to `config.artifact_files` files and `config.artifact_bytes` bytes; `open_artifact` reads the
    files inside the artifact's own folder; `export_artifact` runs when `asks` reports the owner's
    word since the task's latest export, and writes one artifact file as a new file into a
    readable, visible folder outside every `Library`, under a plain name that starts with a letter
    or digit and ends in the export format's extension, an SVG as PNG on request.
    """

    def __init__(
        self,
        show: "Show",
        store: "ArtifactStore",
        owner: "OwnerName",
        local: Callable[[float], datetime],
        clock: Callable[[], float],
        asks: Callable[[str, float], Awaitable[bool]],
        config: "ShowConfig",
    ):
        self._show = show
        self._store = store
        self._owner = owner
        self._local = local
        self._clock = clock
        self._asks = asks
        self._config = config
        self._exporter = ArtifactExport()
        self._exported: dict[str, float] = {}

    def tools(self, task_id: str, label: str, check: "ReadCheck") -> list[SdkMcpTool[Any]]:
        """Returns the artifact tools of the task `task_id`, shown under `label`."""
        owner = self._owner.label
        save_schema = {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "A short title."},
                "description": {
                    "type": "string",
                    "description": (
                        f"What it is, what it is for and what {owner} asked, in two or three "
                        "sentences."
                    ),
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Absolute paths of source files to keep beside it, such as a CAD script "
                        "or a STEP export."
                    ),
                },
            },
            "required": ["title", "description"],
        }

        async def save_artifact(args: dict[str, Any]) -> dict[str, Any]:
            return await self._save(args, task_id, check)

        async def list_artifacts(args: dict[str, Any]) -> dict[str, Any]:
            return await self._list(args)

        async def open_artifact(args: dict[str, Any]) -> dict[str, Any]:
            return await self._open(args, task_id, label)

        async def export_artifact(args: dict[str, Any]) -> dict[str, Any]:
            return await self._export(args, task_id, check)

        return [
            tool(
                "save_artifact",
                SAVE_DESCRIPTION.format(owner=owner),
                save_schema,
            )(save_artifact),
            tool(
                "list_artifacts",
                LIST_DESCRIPTION.format(owner=owner),
                LIST_SCHEMA,
            )(list_artifacts),
            tool("open_artifact", OPEN_DESCRIPTION, OPEN_SCHEMA)(open_artifact),
            tool(
                "export_artifact",
                EXPORT_DESCRIPTION.format(owner=owner),
                EXPORT_SCHEMA,
            )(export_artifact),
        ]

    async def _save(
        self,
        args: dict[str, Any],
        task_id: str,
        check: "ReadCheck",
    ) -> dict[str, Any]:
        panel = self._show.panel(task_id)
        shown_ts = panel.shown_ts if panel is not None else 0.0
        latest = await asyncio.to_thread(self._store.latest, task_id)
        if not await self._asks(task_id, max(shown_ts, latest)):
            return text(WAIT_LINE.format(owner=self._owner.label))
        sources = [Path(panel.source)] if panel is not None else []
        entries = args.get("files") or []
        count = len(sources) + len(entries)
        if count > self._config.artifact_files:
            return text(
                f"An artifact keeps up to {self._config.artifact_files} files; this one names "
                f"{count}, the panel's file included."
            )
        for entry in entries:
            file = Path(entry)
            if not file.is_absolute():
                return text(f"Give absolute paths in `files`; {entry} is relative.")
            reason = await check.reason(str(file))
            if reason:
                return text(f"{reason}; an artifact keeps files you can read.")
            if not file.is_file():
                return text(f"{entry} is missing; give the path of a file that exists.")
            size = file.stat().st_size
            if size > self._config.max_bytes:
                return text(
                    f"{file.name} is {size / 1e6:.1f} MB; the panel takes up to "
                    f"{self._config.max_bytes / 1e6:.0f} MB."
                )
            sources.append(file)
        if not sources:
            return text("Your panel is empty; show the work first or name its files in `files`.")
        total = sum(source.stat().st_size for source in sources)
        if total > self._config.artifact_bytes:
            return text(
                f"These files come to {total / 1e6:.1f} MB; an artifact keeps up to "
                f"{self._config.artifact_bytes / 1e6:.0f} MB."
            )
        artifact = await asyncio.to_thread(
            self._store.save,
            new_id("AR"),
            args["title"],
            args["description"],
            task_id,
            sources,
            self._clock(),
        )
        logger.info("Artifact {} saved from {}", artifact.artifact_id, task_id)
        return text(
            f"Saved as {artifact.artifact_id}: «{args['title']}» with "
            f"{', '.join(artifact.files)}. Any later task finds it with `list_artifacts` and "
            "shows it with `open_artifact`."
        )

    async def _list(self, args: dict[str, Any]) -> dict[str, Any]:
        query = args.get("query") or None
        artifacts = await asyncio.to_thread(self._store.search, query, args.get("n") or 20)
        if not artifacts:
            if query is None:
                return text(f"{self._owner.label} has kept 0 artifacts so far.")
            return text(
                f"«{query}» matches 0 kept artifacts; run `list_artifacts` alone to list the "
                "latest."
            )
        return text(
            "\n".join(
                f"{artifact.artifact_id} · {self._local(artifact.created_ts):%Y-%m-%d} · "
                f"{artifact.title}: {artifact.description} "
                f"(files: {', '.join(artifact.files)})"
                for artifact in artifacts
            )
        )

    async def _open(
        self,
        args: dict[str, Any],
        task_id: str,
        label: str,
    ) -> dict[str, Any]:
        artifact = await asyncio.to_thread(self._store.get, args["artifact_id"])
        if artifact is None:
            return text(
                f"The id {args['artifact_id']} matches 0 saved artifacts; `list_artifacts` "
                "lists them."
            )
        main = self._store.folder(artifact.artifact_id) / artifact.main
        line = await self._show.show_file(task_id, label, artifact.title, main)
        body, others = await asyncio.to_thread(self._files_text, artifact)
        parts = [line, ""]
        if body:
            parts.append(body)
        if others:
            parts.append(f"Other files: {', '.join(others)}")
        return text("\n".join(parts))

    async def _export(
        self, args: dict[str, Any], task_id: str, check: "ReadCheck"
    ) -> dict[str, Any]:
        artifact = await asyncio.to_thread(self._store.get, args["artifact_id"])
        if artifact is None:
            return text(
                f"The id {args['artifact_id']} matches 0 saved artifacts; `list_artifacts` "
                "lists them."
            )
        file = args.get("file") or artifact.main
        if file not in artifact.files:
            return text(
                f"{artifact.artifact_id} holds {', '.join(artifact.files)}; name one of them in "
                "`file`."
            )
        png = bool(args.get("png"))
        source = self._store.folder(artifact.artifact_id) / file
        if png and source.suffix.lower() != ".svg":
            return text(f"`png` converts an .svg file; {file} goes across as it is with `png` off.")
        folder = Path(args["folder"])
        if not folder.is_absolute():
            return text(f"Give the folder as an absolute path; {args['folder']} is relative.")
        reason = await check.reason(str(folder))
        if reason:
            return text(f"{reason}; a copy goes into a folder you can read.")
        if not folder.is_dir():
            return text(f"{folder} is missing; give the path of a folder that exists.")
        if any(part == "Library" or part.startswith(".") for part in folder.resolve().parts):
            return text(
                f"{folder} is a system or hidden folder; a copy goes into one of "
                f"{self._owner.label}'s visible folders, such as the Desktop or Documents."
            )
        suffix = ".png" if png else source.suffix
        name = args.get("name") or f"{source.stem}{suffix}"
        if (
            Path(name).name != name
            or "/" in name
            or not name[:1].isalnum()
            or Path(name).suffix.lower() != suffix.lower()
        ):
            return text(
                f"Give `name` as a plain file name that starts with a letter or digit and ends "
                f"in {suffix}."
            )
        target = folder / name
        if not await self._asks(task_id, self._exported.get(task_id, 0.0)):
            return text(
                f"Export waits for {self._owner.label}'s own word in this conversation: call "
                "`export_artifact` once he asks for the copy."
            )
        try:
            await self._exporter.write(source, target, png)
        except FileExistsError:
            return text(
                f"{target} already holds a file of {self._owner.label}'s; give a new name in "
                "`name`."
            )
        except RuntimeError as error:
            return text(f"The PNG conversion of {file} stopped: {error}")
        self._exported[task_id] = self._clock()
        logger.info("Artifact {} exported to {}", artifact.artifact_id, target)
        return text(f"Copied {file} of {artifact.artifact_id} to {target}.")

    def _files_text(self, artifact: "Artifact") -> tuple[str, list[str]]:
        blocks: list[str] = []
        others: list[str] = []
        for name in artifact.files:
            path = self._store.folder(artifact.artifact_id) / name
            if path.suffix.lower() in TEXT:
                body = path.read_text(encoding="utf-8", errors="replace")
                blocks.append(f"--- {name} ---\n{body}")
            else:
                others.append(f"{name} ({path.stat().st_size / 1e6:.1f} MB)")
        body = "\n".join(blocks)
        if len(body) > self._config.artifact_chars:
            body = (
                f"{body[: self._config.artifact_chars]}\n"
                f"(cut at {self._config.artifact_chars} characters)"
            )
        return body, others
