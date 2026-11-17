"""The Pages, Keynote and Numbers tools of a worker: one document layer and three editors."""

import os
import unicodedata
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool
from loguru import logger

from jarvis.mac.iwork_content import IWorkContent
from jarvis.mac.iwork_documents import IWorkDocuments
from jarvis.mac.keynote_document import KeynoteDocument
from jarvis.mac.numbers_document import NumbersDocument
from jarvis.mac.pages_document import PagesDocument
from jarvis.mac.tool_reply import STAGED, guarded
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, READ_ONLY, text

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
PATH = {
    "type": "string",
    "description": "The document's absolute file path, ending in .pages, .key or .numbers.",
}
TEXT = {"type": "string", "description": "The text to write."}

DOCUMENTS = (
    "iwork_documents",
    "Lists the documents open in Pages, Keynote and Numbers that the task may read, each with "
    "its app, name, path and whether it holds unsaved changes. Apps that are closed stay closed.",
    EMPTY_SCHEMA,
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
            "items": {
                "type": "boolean",
                "description": "true to add every table and item of each page, slide or sheet, "
                "with each item's kind, number, position, size and text.",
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
    "`save_as`; the open document then lives at the new path. `password` with `hint` sets the "
    "document's password, and `remove_password` with the current `password` removes it; both "
    "stage for the owner's yes and save once he agrees.",
    {
        "type": "object",
        "properties": {
            "path": PATH,
            "save_as": {
                "type": "string",
                "description": "A new absolute path with the same ending, inside the write "
                "folders.",
            },
            "password": {"type": "string", "description": "The password to set or remove."},
            "hint": {"type": "string", "description": "The hint that goes with a new password."},
            "remove_password": {
                "type": "boolean",
                "description": "true removes the password `password` names.",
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
    "Microsoft Excel, CSV and Numbers 09. `options` takes the app's export options by name: "
    "Pages title, author, genre, language, publisher, cover, fixed_layout, password, "
    "password_hint, image_quality (Good, Better, Best), include_comments, include_annotations; "
    "Keynote compression_factor, image_format (JPEG, PNG, TIFF), movie_format (format360p to "
    "format2160p, native size), movie_codec, movie_framerate, export_style (IndividualSlides, "
    "SlideWithNotes, Handouts), all_stages, skipped_slides, borders, slide_numbers, date, "
    "raw_kpf, password, password_hint, include_comments, pdf_image_quality; Numbers "
    "exclude_summary_worksheet, password, password_hint, image_quality, include_comments. An "
    "export with a password stages for the owner's yes.",
    {
        "type": "object",
        "properties": {
            "path": PATH,
            "to": {"type": "string", "description": "The new file's absolute path."},
            "format": {"type": "string", "description": "One of the app's export formats."},
            "options": {"type": "object", "description": "Export options by name."},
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

SHARED_OPS = [
    "add_table",
    "delete_table",
    "set_table",
    "set_cells",
    "set_range",
    "merge",
    "unmerge",
    "clear",
    "sort",
    "add_rows",
    "add_columns",
    "delete_rows",
    "delete_columns",
    "row_height",
    "column_width",
    "add_item",
    "set_item",
    "delete_item",
    "set_document",
]
REQUIRED = {
    "append": ("text",),
    "replace": ("find", "text"),
    "set_body": ("text",),
    "fill_placeholder": ("tag", "text"),
    "set_section": ("section", "text"),
    "set_page": ("page", "text"),
    "retag_placeholder": ("tag", "new_tag"),
    "style": ("paragraph",),
    "add_slide": (),
    "set_slide": ("n",),
    "remove_slide": ("n",),
    "duplicate_slide": ("n",),
    "move_slide": ("n", "to"),
    "transition": ("n", "effect"),
    "make_image_slides": ("files",),
    "play": ("action",),
    "add_sheet": ("name",),
    "delete_sheet": ("sheet",),
    "rename_sheet": ("sheet", "name"),
    "transpose": (),
    "remove": (),
    "add_row_above": ("cell",),
    "add_row_below": ("cell",),
    "add_column_before": ("cell",),
    "add_column_after": ("cell",),
    "add_table": ("name", "rows", "columns"),
    "delete_table": (),
    "set_table": ("props",),
    "set_cells": ("start", "values"),
    "set_range": ("range",),
    "merge": ("range",),
    "unmerge": ("range",),
    "clear": ("range",),
    "sort": ("column", "direction"),
    "add_rows": ("count",),
    "add_columns": ("count",),
    "delete_rows": ("row",),
    "delete_columns": ("column",),
    "row_height": ("row", "height"),
    "column_width": ("column", "width"),
    "add_item": ("item",),
    "set_item": ("item", "props"),
    "delete_item": ("item",),
    "set_document": ("props",),
}
SHARED_DESCRIPTION = (
    " Every app also takes the shared ops on a table (the place's first by default, or "
    "`table`): `add_table` (`name`, `rows`, `columns`), `delete_table`, `set_table` (`props`: "
    "name, row_count, column_count, header_row_count, header_column_count, footer_row_count), "
    "`set_cells` (`values`, rows of values from cell `start` on; a text starting with = enters "
    "a formula), `set_range` (`range`, `value` for its top-left cell, `props`: format, "
    "font_name, font_size, text_color, background_color, alignment, vertical_alignment, "
    "text_wrap), `merge`, `unmerge`, `clear` (`range`), `sort` (`column` letter, `direction`, "
    "`range` of rows), `add_rows` and `add_columns` (`count`), `delete_rows` (`row`, `count`), "
    "`delete_columns` (`column`, `count`), `row_height` (`row`, `height`), `column_width` "
    "(`column`, `width`); on items: `add_item` (`item`, `props`: position as [x, y], width, "
    "height, rotation, opacity, locked, text, font, size, color, description, "
    "reflection_showing, reflection_value; `file` for an image, movie or audio clip), "
    "`set_item` and `delete_item` (`item`, `index`, `props`); and `set_document` (`props`). "
    "A merge stays inside the header rows, the header columns, the footer rows or the body; a "
    "write into a merged range lands in its top-left cell. Colours read like #FF8800. "
    "iwork_save keeps the edits."
)
SHARED_PROPERTIES = {
    "table": {"type": "string", "description": "The table's name; the place's first by default."},
    "start": {"type": "string", "description": "set_cells: the top-left cell, like B2."},
    "values": {
        "type": "array",
        "items": {"type": "array", "items": {"type": ["string", "number", "boolean"]}},
        "description": "set_cells: the rows of values.",
    },
    "range": {"type": "string", "description": "A range like A1:B3, or one cell like C2."},
    "value": {
        "type": ["string", "number", "boolean"],
        "description": "set_range: the value of the range's top-left cell.",
    },
    "column": {"type": "string", "description": "A column's letter."},
    "row": {"type": "integer", "minimum": 1, "description": "A row's number."},
    "direction": {"type": "string", "enum": ["ascending", "descending"]},
    "count": {"type": "integer", "minimum": 1, "description": "How many rows or columns."},
    "height": {"type": "number", "description": "row_height: points."},
    "width": {"type": "number", "description": "column_width: points."},
    "name": {"type": "string", "description": "The new name of a table or sheet."},
    "rows": {"type": "integer", "minimum": 1, "description": "add_table: rows."},
    "columns": {"type": "integer", "minimum": 1, "description": "add_table: columns."},
    "item": {
        "type": "string",
        "enum": [
            "text_item",
            "shape",
            "image",
            "line",
            "movie",
            "audio_clip",
            "chart",
            "group",
        ],
        "description": "The kind of item.",
    },
    "index": {
        "type": "integer",
        "minimum": 1,
        "description": "The item's number among its kind in the place, as iwork_read lists it.",
    },
    "file": {"type": "string", "description": "add_item: the absolute path of a media file."},
    "props": {"type": "object", "description": "The properties to set, by name."},
}


def _edit(name: str, description: str, ops: list[str], properties: dict) -> tuple:
    return (
        name,
        description + SHARED_DESCRIPTION,
        {
            "type": "object",
            "properties": {
                "path": PATH,
                "op": {"type": "string", "enum": ops + SHARED_OPS},
                **properties,
                **SHARED_PROPERTIES,
            },
            "required": ["path", "op"],
        },
    )


PAGES_EDIT = _edit(
    "pages_edit",
    "Edits a Pages document inside the task's write folders. `append` adds `text` as a new "
    "paragraph at the end; `replace` swaps the one passage matching `find` exactly, inside one "
    "paragraph, for `text` and keeps the rest of the document as it stands; `set_body` writes "
    "the whole body in the body style; `fill_placeholder` fills the template placeholder `tag` "
    "with `text`; `set_section` writes `text` as section `section`'s body; `set_page` writes "
    "`text` as page `page`'s body; `retag_placeholder` renames placeholder `tag` to `new_tag`; "
    "`style` sets "
    "paragraph `paragraph`'s `font`, `size` and `color`. The place of tables and items is page "
    "`page`, page 1 by default; `set_document` takes facing_pages.",
    [
        "append",
        "replace",
        "set_body",
        "fill_placeholder",
        "set_section",
        "set_page",
        "retag_placeholder",
        "style",
    ],
    {
        "text": TEXT,
        "find": {"type": "string", "description": "replace: the exact passage to swap."},
        "tag": {"type": "string", "description": "The placeholder's tag."},
        "new_tag": {"type": "string", "description": "retag_placeholder: the new tag."},
        "section": {"type": "integer", "minimum": 1, "description": "set_section: its number."},
        "paragraph": {"type": "integer", "minimum": 1, "description": "style: its number."},
        "font": {"type": "string", "description": "style: a font name like Helvetica-Bold."},
        "size": {"type": "number", "description": "style: the size in points."},
        "color": {"type": "string", "description": "style: a colour like #FF8800."},
        "page": {"type": "integer", "minimum": 1, "description": "The page of tables and items."},
    },
)

PLAY_ACTIONS = [
    "start",
    "next",
    "previous",
    "stop",
    "show_slide_switcher",
    "hide_slide_switcher",
    "move_slide_switcher_forward",
    "move_slide_switcher_backward",
    "cancel_slide_switcher",
    "accept_slide_switcher",
]

KEYNOTE_EDIT = _edit(
    "keynote_edit",
    "Edits and plays a Keynote deck inside the task's write folders. `add_slide` appends a "
    "slide in `layout` with any of `title`, `body` and `notes`; `set_slide` changes slide `n`'s "
    "`layout`, `title`, `body`, `notes`, `skipped`, `title_showing` and `body_showing`; "
    "`remove_slide` removes slide `n`; `duplicate_slide` copies slide `n` after slide `to` "
    "(itself by default); `move_slide` moves slide `n` to position `to`; `transition` sets "
    "slide `n`'s `effect`, such as dissolve or push, with `duration`, `delay` and `automatic`, "
    "true or false; "
    "`make_image_slides` adds one slide per image of `files`, with `set_titles` and `layout`; "
    "`play` runs `action` start (from slide `n`), next, previous, stop, show_slide_switcher, "
    "hide_slide_switcher, move_slide_switcher_forward, move_slide_switcher_backward, "
    "cancel_slide_switcher or accept_slide_switcher. A chart is `add_item` with item chart. "
    "The place of tables and items is slide `n`; `set_document` takes slide_numbers_showing, "
    "auto_loop, auto_play, auto_restart, maximum_idle_duration, width, height, theme and "
    "current_slide.",
    [
        "add_slide",
        "set_slide",
        "remove_slide",
        "duplicate_slide",
        "move_slide",
        "transition",
        "make_image_slides",
        "play",
    ],
    {
        "n": {"type": "integer", "minimum": 1, "description": "The slide's number."},
        "to": {"type": "integer", "minimum": 1, "description": "The target slide position."},
        "layout": {"type": "string", "description": "A layout iwork_read lists."},
        "title": {"type": "string", "description": "The slide's title."},
        "body": {"type": "string", "description": "The slide's body text."},
        "notes": {"type": "string", "description": "The slide's presenter notes."},
        "skipped": {"type": "boolean", "description": "true skips the slide in the show."},
        "title_showing": {"type": "boolean", "description": "Whether the title shows."},
        "body_showing": {"type": "boolean", "description": "Whether the body shows."},
        "effect": {"type": "string", "description": "transition: the effect's name."},
        "duration": {"type": "number", "description": "transition: seconds it lasts."},
        "delay": {"type": "number", "description": "transition: seconds before it runs."},
        "automatic": {"type": "boolean", "description": "transition: whether it runs alone."},
        "files": {
            "type": "array",
            "items": {"type": "string"},
            "description": "make_image_slides: absolute paths of images.",
        },
        "set_titles": {
            "type": "boolean",
            "description": "make_image_slides: the file names become the titles.",
        },
        "action": {"type": "string", "enum": PLAY_ACTIONS},
    },
)

NUMBERS_EDIT = _edit(
    "numbers_edit",
    "Edits a Numbers document inside the task's write folders. `add_sheet` adds the sheet "
    "`name`, `delete_sheet` deletes `sheet`, `rename_sheet` names `sheet` `name`; on a table, "
    "`transpose` swaps rows and columns, `remove` removes `row` or `column`, and "
    "`add_row_above`, `add_row_below`, `add_column_before` and `add_column_after` insert beside "
    "`cell`. The place of tables and items is `sheet`, the first by default; `set_table` also "
    "takes filtered, header_rows_frozen and header_columns_frozen; `set_document` takes "
    "active_sheet.",
    [
        "add_sheet",
        "delete_sheet",
        "rename_sheet",
        "transpose",
        "remove",
        "add_row_above",
        "add_row_below",
        "add_column_before",
        "add_column_after",
    ],
    {
        "sheet": {"type": "string", "description": "The sheet's name; the first by default."},
        "cell": {"type": "string", "description": "The cell to insert beside, like B3."},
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
    a read-back naming the app, file, folder and last change, and a password change stages with
    a read-back naming the action and the document; the password travels only as argv. The edit
    tools pass the shared table, item and document ops to `content` and the rest to the app's
    document class, and every media file they place passes `readable`. A slideshow belongs to
    the task, named by `task()`, that started it: only that task moves or stops it, and its
    close of the deck or `end(task_id)` stops it. An export with a password stages like a
    password change. Reads end at `guard` characters.
    """

    def __init__(
        self,
        documents: IWorkDocuments,
        pages: PagesDocument,
        keynote: KeynoteDocument,
        numbers: NumbersDocument,
        content: IWorkContent,
        stage: Callable[[str, Callable[[], Awaitable[str]]], str],
        owner_label: str,
        readable: Callable[[str], Awaitable[str | None]],
        writable: Callable[[str], Awaitable[str | None]],
        guard: int,
        task: Callable[[], str],
    ):
        self._documents = documents
        self._pages = pages
        self._keynote = keynote
        self._numbers = numbers
        self._content = content
        self._stage = stage
        self._owner = owner_label
        self._readable = readable
        self._writable = writable
        self._guard = guard
        self._task = task
        self._shows: dict[str, str] = {}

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
            if args.get("items", False):
                content += "\n\n" + await self._content.outline(app, path)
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
        if args.get("remove_password", False) and "password" not in args:
            return text("remove_password takes password.")
        if "password" in args:
            return await self._password(path, args)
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
        options = args.get("options", {})
        if "password" not in options:
            await self._documents.open(path)
            await self._documents.export(path, to, args["format"], options)
            return text(f"Exported {path} as {args['format']} to {to}.")
        readback = (
            f"Export the {app.name} document {Path(path).name} as {args['format']} to {to}, "
            "locked with the password you gave."
        )

        async def run() -> str:
            await self._documents.open(path)
            await self._documents.export(path, to, args["format"], options)
            return f"Exported {path} as {args['format']} to {to} with a password."

        action_id = self._stage(readback, run)
        return text(STAGED.format(id=action_id, owner=self._owner, readback=readback))

    async def _close(self, args: dict[str, Any]) -> dict[str, Any]:
        path = _path(args["path"])
        self._documents.app(path)
        if not self._documents.opened(path):
            return text(f"{path} stays open: {self._owner} opened it, and it is his to close.")
        if self._shows.get(self._task()) == path:
            await self._keynote.edit(path, "play", {"action": "stop"})
            del self._shows[self._task()]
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
            for media in [args.get("file", ""), *args.get("files", [])]:
                if reason is None and media:
                    reason = await self._readable(_path(media))
            if reason is not None:
                return text(reason)
            await self._documents.open(path)
            fields = {key: value for key, value in args.items() if key not in ("path", "op")}
            for key in ("file",):
                if key in fields:
                    fields[key] = _path(fields[key])
            if "files" in fields:
                fields["files"] = [_path(media) for media in fields["files"]]
            if op == "play":
                refusal = self._play(path, args["action"])
                if refusal:
                    return text(refusal)
            if op in SHARED_OPS:
                reply = await self._content.edit(self._documents.app(path), path, op, fields)
            else:
                reply = await document.edit(path, op, fields)
            return text(reply)

        return edit

    async def _password(self, path: str, args: dict[str, Any]) -> dict[str, Any]:
        app = self._documents.app(path)
        await self._documents.open(path)
        remove = args.get("remove_password", False)
        password, hint = args["password"], args.get("hint", "")
        file = Path(path)
        if remove:
            readback = (
                f"Remove the password from the {app.name} document {file.name} in {file.parent}."
            )
        else:
            readback = (
                f"Set a password on the {app.name} document {file.name} in {file.parent}; it then "
                "opens only with the password you gave."
            )

        async def run() -> str:
            await self._documents.open(path)
            return await self._documents.password(path, password, hint, remove)

        action_id = self._stage(readback, run)
        return text(STAGED.format(id=action_id, owner=self._owner, readback=readback))

    async def end(self, task_id: str):
        """Stops the slideshow `task_id` started when it still runs."""
        path = self._shows.pop(task_id, None)
        if path is not None:
            await self._keynote.edit(path, "play", {"action": "stop"})
            logger.info("Slideshow of {} stopped with task {}", path, task_id)

    def _play(self, path: str, action: str) -> str:
        if action not in PLAY_ACTIONS:
            return f"play takes {', '.join(PLAY_ACTIONS)}."
        task = self._task()
        if action == "start":
            self._shows[task] = path
            return ""
        if self._shows.get(task) != path:
            return f"{action} acts on a show this task started from {path} with play start."
        if action == "stop":
            del self._shows[task]
        return ""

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
