"""The Pages, Keynote and Numbers tools of a worker: one document layer and three editors."""

import os
import unicodedata
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

from jarvis.mac.iwork_documents import IWorkDocuments
from jarvis.mac.keynote_document import KeynoteDocument
from jarvis.mac.numbers_document import NumbersDocument
from jarvis.mac.pages_document import PagesDocument
from jarvis.mac.tool_reply import guarded, text

READ_ONLY = ToolAnnotations(readOnlyHint=True)
STAGED = (
    "Staged as {id}. The gate reads this back to {owner} in its turn, one staged action at a "
    "time: «{readback}». Finish the parts of the task that stand without his answer, then end "
    "your turn and name the open action in `detail`. A message follows with `{id} done: ...`, "
    "`{id} failed: ...`, `{id} dropped: ...` or `{id} expired: ...`."
)
FORMATS = {
    "Pages": ["PDF", "Microsoft Word", "EPUB", "unformatted text", "formatted text", "Pages 09"],
    "Keynote": [
        "PDF",
        "Microsoft PowerPoint",
        "HTML",
        "QuickTime movie",
        "slide images",
        "Keynote 09",
    ],
    "Numbers": ["PDF", "Microsoft Excel", "CSV", "Numbers 09"],
}
REQUIRED = {
    "append": ("text",),
    "replace": ("find", "text"),
    "set_body": ("text",),
    "fill_placeholder": ("tag", "text"),
    "add_slide": (),
    "set_slide": ("n",),
    "remove_slide": ("n",),
    "transition": ("n", "effect"),
    "set_cells": ("start", "values"),
    "add_rows": ("count",),
    "add_columns": ("count",),
    "clear": ("range",),
    "sort": ("column", "direction"),
    "add_sheet": ("name",),
    "add_table": ("name", "rows", "columns"),
}
PATH = {
    "type": "string",
    "description": "The document's absolute file path, ending in .pages, .key or .numbers.",
}
TEXT = {"type": "string", "description": "The text to write."}

DOCUMENTS = (
    "iwork_documents",
    "Lists the documents open in Pages, Keynote and Numbers that the task may read, each with "
    "its app, name, path and whether it holds unsaved changes. Apps that are closed stay closed.",
    {"type": "object", "properties": {}},
    READ_ONLY,
)

READ = (
    "iwork_read",
    "Opens a Pages, Keynote or Numbers document in the background when it is closed and returns "
    "its content as text: a Pages body by section with its placeholder tags, a Keynote deck's "
    "slides with titles, bodies, presenter notes and transitions, or a Numbers document's "
    "tables as tab-separated rows. A long text ends with the offset that continues it.",
    {
        "type": "object",
        "properties": {
            "path": PATH,
            "section": {
                "type": "integer",
                "minimum": 1,
                "description": "Pages: the one section to read; every section by default.",
            },
            "first_slide": {
                "type": "integer",
                "minimum": 1,
                "description": "Keynote: the first slide to read; slide 1 by default.",
            },
            "last_slide": {
                "type": "integer",
                "minimum": 1,
                "description": "Keynote: the last slide to read; the deck's end by default.",
            },
            "sheet": {"type": "string", "description": "Numbers: the one sheet to read."},
            "table": {"type": "string", "description": "Numbers: the one table to read."},
            "formulas": {
                "type": "boolean",
                "description": "Numbers: true to list each cell's formula under its table.",
            },
            "offset": {
                "type": "integer",
                "minimum": 0,
                "description": "The character the text starts at, as a previous read gave it.",
            },
        },
        "required": ["path"],
    },
    READ_ONLY,
)

CREATE = (
    "iwork_create",
    "Makes a new Pages, Keynote or Numbers document, picked by the path's ending, and saves it "
    "at that path inside the task's write folders; it stays open for edits.",
    {
        "type": "object",
        "properties": {
            "path": {**PATH, "description": "The new file's absolute path; a free name."},
            "template": {
                "type": "string",
                "description": "The Pages or Numbers template, or Keynote theme, by name, such "
                "as Blank or White; the app's default when left out.",
            },
        },
        "required": ["path"],
    },
)

SAVE = (
    "iwork_save",
    "Saves a document inside the task's write folders, or saves it as a new file there with "
    "`save_as`; the open document then lives at the new path.",
    {
        "type": "object",
        "properties": {
            "path": PATH,
            "save_as": {
                "type": "string",
                "description": "A new absolute path with the same ending, inside the write "
                "folders.",
            },
        },
        "required": ["path"],
    },
)

EXPORT = (
    "iwork_export",
    "Exports a readable document to a new file inside the task's write folders. Pages takes "
    "PDF, Microsoft Word, EPUB, unformatted text, formatted text and Pages 09; Keynote PDF, "
    "Microsoft PowerPoint, HTML, QuickTime movie, slide images and Keynote 09; Numbers PDF, "
    "Microsoft Excel, CSV and Numbers 09.",
    {
        "type": "object",
        "properties": {
            "path": PATH,
            "to": {"type": "string", "description": "The new file's absolute path."},
            "format": {"type": "string", "description": "One of the app's export formats."},
        },
        "required": ["path", "to", "format"],
    },
)

CLOSE = (
    "iwork_close",
    "Closes a document the task opened or created. A document inside the write folders saves "
    "as it closes; any other document closes when it holds no changes. Documents the owner "
    "opened stay open.",
    {
        "type": "object",
        "properties": {
            "path": PATH,
            "discard": {
                "type": "boolean",
                "description": "true closes without saving and drops the changes; set it only "
                "when the owner asked to drop them.",
            },
        },
        "required": ["path"],
    },
)

DELETE = (
    "iwork_delete",
    "Moves a document inside the task's write folders to the Trash, after the owner says yes. "
    "It stages for his yes.",
    {"type": "object", "properties": {"path": PATH}, "required": ["path"]},
)

PAGES_EDIT = (
    "pages_edit",
    "Edits the body of a Pages document inside the task's write folders: `append` adds `text` "
    "as a new paragraph at the end, `replace` swaps the one passage matching `find` exactly, "
    "inside one paragraph, for `text` and keeps the rest of the document as it stands, "
    "`set_body` writes the whole body in the body style, `fill_placeholder` fills the template "
    "placeholder `tag` with `text`. iwork_save keeps the edits.",
    {
        "type": "object",
        "properties": {
            "path": PATH,
            "op": {"type": "string", "enum": ["append", "replace", "set_body", "fill_placeholder"]},
            "text": TEXT,
            "find": {"type": "string", "description": "replace: the exact passage to swap."},
            "tag": {"type": "string", "description": "fill_placeholder: the placeholder's tag."},
        },
        "required": ["path", "op"],
    },
)

KEYNOTE_EDIT = (
    "keynote_edit",
    "Edits the slides of a Keynote deck inside the task's write folders: `add_slide` appends a "
    "slide in `layout` with any of `title`, `body` and `notes`; `set_slide` changes the given "
    "fields of slide `n`; `remove_slide` removes slide `n`; `transition` sets slide `n`'s "
    "`effect`, such as dissolve or push, with `duration`, and `delay` to advance on its own. "
    "iwork_save keeps the edits.",
    {
        "type": "object",
        "properties": {
            "path": PATH,
            "op": {
                "type": "string",
                "enum": ["add_slide", "set_slide", "remove_slide", "transition"],
            },
            "n": {"type": "integer", "minimum": 1, "description": "The slide's number."},
            "layout": {"type": "string", "description": "add_slide: a layout iwork_read lists."},
            "title": {"type": "string", "description": "The slide's title."},
            "body": {"type": "string", "description": "The slide's body text."},
            "notes": {"type": "string", "description": "The slide's presenter notes."},
            "skipped": {"type": "boolean", "description": "set_slide: true skips the slide."},
            "effect": {"type": "string", "description": "transition: the effect's name."},
            "duration": {"type": "number", "description": "transition: seconds it lasts."},
            "delay": {"type": "number", "description": "transition: seconds before it runs."},
        },
        "required": ["path", "op"],
    },
)

NUMBERS_EDIT = (
    "numbers_edit",
    "Edits a Numbers document inside the task's write folders, on the table `sheet` and "
    "`table` name, the first of each by default: `set_cells` writes `values`, rows of values, "
    "from cell `start` on, and a text starting with = enters a formula; `add_rows` and "
    "`add_columns` add `count`; `clear` empties `range`, such as A1:B3; `sort` sorts the rows by "
    "`column` letter in `direction`; `add_sheet` adds the sheet `name`; `add_table` adds the "
    "table `name` with `rows` and `columns` to `sheet`. iwork_save keeps the edits.",
    {
        "type": "object",
        "properties": {
            "path": PATH,
            "op": {
                "type": "string",
                "enum": [
                    "set_cells",
                    "add_rows",
                    "add_columns",
                    "clear",
                    "sort",
                    "add_sheet",
                    "add_table",
                ],
            },
            "sheet": {"type": "string", "description": "The sheet's name."},
            "table": {"type": "string", "description": "The table's name."},
            "start": {"type": "string", "description": "set_cells: the top-left cell, like B2."},
            "values": {
                "type": "array",
                "items": {"type": "array", "items": {"type": ["string", "number", "boolean"]}},
                "description": "set_cells: the rows of values.",
            },
            "count": {"type": "integer", "minimum": 1, "description": "How many to add."},
            "range": {"type": "string", "description": "clear: the range, like A1:B3."},
            "column": {"type": "string", "description": "sort: the column's letter."},
            "direction": {"type": "string", "enum": ["ascending", "descending"]},
            "name": {"type": "string", "description": "add_sheet, add_table: the new name."},
            "rows": {"type": "integer", "minimum": 1, "description": "add_table: rows."},
            "columns": {"type": "integer", "minimum": 1, "description": "add_table: columns."},
        },
        "required": ["path", "op"],
    },
)


class IWorkTools:
    """The Pages, Keynote and Numbers tools of a worker, each document named by its path.

    `tools()` returns a fresh list of the ten tools. A document opens and reads once `readable`
    returns None for its path, the read rules every file tool follows. Creating, editing,
    saving, Save As, an export's target and a move to the Trash need `writable` to return None
    for each path they write, the write rules of the task's file tools; any other answer is the
    tool's reply. A read closes a document it opened itself once the content is read, and a
    path is taken as its real path in NFC. A move to the Trash calls `stage(readback, run)` with
    a read-back naming the app, file, folder and last change. Reads end at `guard` characters.
    """

    def __init__(
        self,
        documents: IWorkDocuments,
        pages: PagesDocument,
        keynote: KeynoteDocument,
        numbers: NumbersDocument,
        stage: Callable[[str, Callable[[], Awaitable[str]]], str],
        owner_label: str,
        readable: Callable[[str], Awaitable[str | None]],
        writable: Callable[[str], Awaitable[str | None]],
        guard: int,
    ):
        self._documents = documents
        self._pages = pages
        self._keynote = keynote
        self._numbers = numbers
        self._stage = stage
        self._owner = owner_label
        self._readable = readable
        self._writable = writable
        self._guard = guard

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the iWork tools."""
        return [
            tool(*DOCUMENTS)(guarded(self._list)),
            tool(*READ)(guarded(self._read)),
            tool(*CREATE)(guarded(self._create)),
            tool(*SAVE)(guarded(self._save)),
            tool(*EXPORT)(guarded(self._export)),
            tool(*CLOSE)(guarded(self._close)),
            tool(*DELETE)(guarded(self._delete)),
            tool(*PAGES_EDIT)(guarded(self._editor("Pages", self._pages))),
            tool(*KEYNOTE_EDIT)(guarded(self._editor("Keynote", self._keynote))),
            tool(*NUMBERS_EDIT)(guarded(self._editor("Numbers", self._numbers))),
        ]

    async def _list(self, args: dict[str, Any]) -> dict[str, Any]:
        lines = []
        for item in await self._documents.documents():
            if not item["path"] or await self._readable(item["path"]) is not None:
                continue
            changed = ", unsaved changes" if item["modified"] else ""
            lines.append(f"{item['app']}: {item['name']} at {item['path']}{changed}")
        return text("\n".join(lines) or "The open iWork documents the task may read: none.")

    async def _read(self, args: dict[str, Any]) -> dict[str, Any]:
        path = _path(args["path"])
        app = self._documents.app(path)
        reason = await self._readable(path)
        if reason is not None:
            return text(reason)
        held = self._documents.opened(path)
        await self._documents.open(path)
        try:
            if app.name == "Pages":
                content = await self._pages.read(path, args.get("section", 0))
            elif app.name == "Keynote":
                content = await self._keynote.read(
                    path, args.get("first_slide", 1), args.get("last_slide", 0)
                )
            else:
                content = await self._numbers.read(
                    path, args.get("sheet", ""), args.get("table", ""), args.get("formulas", False)
                )
        finally:
            if not held and self._documents.opened(path):
                await self._documents.close(path, "unmodified")
        offset = args.get("offset", 0)
        end = offset + self._guard
        reply = content[offset:end]
        if end < len(content):
            reply += f"\n[The text continues at offset {end} of {len(content)}.]"
        return text(reply)

    async def _create(self, args: dict[str, Any]) -> dict[str, Any]:
        path = _path(args["path"])
        self._documents.app(path)
        reason = await self._new(path)
        if reason is not None:
            return text(reason)
        name = await self._documents.create(path, args.get("template", ""))
        return text(f"Created {name} at {path} and saved it; it stays open for edits.")

    async def _save(self, args: dict[str, Any]) -> dict[str, Any]:
        path = _path(args["path"])
        self._documents.app(path)
        reason = await self._writable(path)
        if reason is not None:
            return text(reason)
        save_as = _path(args["save_as"]) if args.get("save_as") else ""
        if save_as:
            if Path(save_as).suffix.lower() != Path(path).suffix.lower():
                return text(f"{save_as} takes the ending {Path(path).suffix} of the document.")
            reason = await self._new(save_as)
            if reason is not None:
                return text(reason)
        await self._documents.open(path)
        await self._documents.save(path, save_as)
        return text(f"Saved {path} as {save_as}." if save_as else f"Saved {path}.")

    async def _export(self, args: dict[str, Any]) -> dict[str, Any]:
        path = _path(args["path"])
        to = _path(args["to"])
        app = self._documents.app(path)
        formats = FORMATS[app.name]
        if args["format"] not in formats:
            return text(f"{app.name} exports as {', '.join(formats)}.")
        reason = await self._readable(path) or await self._new(to)
        if reason is not None:
            return text(reason)
        await self._documents.open(path)
        await self._documents.export(path, to, args["format"])
        return text(f"Exported {path} as {args['format']} to {to}.")

    async def _close(self, args: dict[str, Any]) -> dict[str, Any]:
        path = _path(args["path"])
        self._documents.app(path)
        if not self._documents.opened(path):
            return text(f"{path} stays open: {self._owner} opened it, and it is his to close.")
        if args.get("discard", False):
            saving = "no"
        elif await self._writable(path) is None:
            saving = "yes"
        else:
            saving = "unmodified"
        await self._documents.close(path, saving)
        return text(f"Closed {path}" + (", changes dropped." if saving == "no" else "."))

    async def _delete(self, args: dict[str, Any]) -> dict[str, Any]:
        path = _path(args["path"])
        app = self._documents.app(path)
        reason = await self._writable(path)
        if reason is not None:
            return text(reason)
        if not os.path.exists(path):
            return text(f"{path} names a file that exists nowhere.")
        changed = datetime.fromtimestamp(os.stat(path).st_mtime).strftime("%-d %B %Y at %H:%M")
        file = Path(path)
        readback = (
            f"Move the {app.name} document {file.name} in {file.parent}, last changed "
            f"{changed}, to the Trash."
        )
        action_id = self._stage(readback, lambda: self._documents.trash(path))
        return text(STAGED.format(id=action_id, owner=self._owner, readback=readback))

    def _editor(
        self, name: str, document: PagesDocument | KeynoteDocument | NumbersDocument
    ) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
        async def edit(args: dict[str, Any]) -> dict[str, Any]:
            path = _path(args["path"])
            if self._documents.app(path).name != name:
                return text(f"{path} belongs to another app; this tool edits {name} documents.")
            op = args["op"]
            missing = [key for key in REQUIRED[op] if key not in args]
            if missing:
                return text(f"{op} takes {', '.join(missing)}.")
            reason = await self._writable(path)
            if reason is not None:
                return text(reason)
            await self._documents.open(path)
            fields = {key: value for key, value in args.items() if key not in ("path", "op")}
            return text(await document.edit(path, op, fields))

        return edit

    async def _new(self, path: str) -> str | None:
        reason = await self._writable(path)
        if reason is None and os.path.exists(path):
            return f"{path} already exists; pick a free name."
        return reason


def _path(raw: str) -> str:
    path = os.path.expanduser(raw)
    if not os.path.isabs(path):
        raise ValueError(f"{raw} is relative; the iWork tools take absolute paths.")
    return unicodedata.normalize("NFC", os.path.realpath(path))
