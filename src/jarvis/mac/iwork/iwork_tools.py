"""The Pages, Keynote and Numbers tools: one document layer and three editors."""

import os
from collections.abc import Awaitable, Callable
from pathlib import Path

from loguru import logger

from jarvis.mac.checked_path import checked_path, real_path
from jarvis.mac.iwork.iwork_args import (
    Close,
    Create,
    Document,
    Export,
    KeynoteEdit,
    NumbersEdit,
    PagesEdit,
    Read,
    Save,
    TableAndItems,
)
from jarvis.mac.iwork.iwork_content import IWorkContent
from jarvis.mac.iwork.iwork_documents import IWorkDocuments
from jarvis.mac.iwork.keynote_document import KeynoteDocument
from jarvis.mac.iwork.numbers_document import NumbersDocument
from jarvis.mac.iwork.operations import OPERATIONS, REQUIRED, SHARED
from jarvis.mac.iwork.pages_document import PagesDocument
from jarvis.mac.long_text import page
from jarvis.tools import Act, Tool
from jarvis.tools.reply import EMPTY_SCHEMA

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
DOCUMENTS = (
    "Lists the readable documents open in Pages, Keynote and Numbers.\n"
    "\n"
    "- Each line holds the app, name, path and whether the document holds unsaved changes.\n"
    "- Apps that are closed stay closed."
)
READ = (
    "Returns the content of a Pages, Keynote or Numbers document as text.\n"
    "\n"
    "- A closed document opens in the background.\n"
    "- A Pages body comes by section with its placeholder tags; a Keynote deck comes with "
    "each slide's title, body, presenter notes and transitions; a Numbers document comes as "
    "its tables in tab-separated rows.\n"
    "- A long text ends with the offset that continues it."
)
CREATE = (
    "Makes a new Pages, Keynote or Numbers document and saves it at a path inside the write "
    "folders.\n"
    "\n"
    "- The path's ending picks the app.\n"
    "- The document stays open for edits."
)
SAVE = (
    "Saves a document inside the write folders.\n"
    "\n"
    "- `save_as` saves it as a new file there; the open document then lives at the new path.\n"
    "- `password` with `hint` sets the document's password; `remove_password` with the "
    "current `password` removes it."
)
EXPORT = (
    "Exports a readable document to a new file inside the write folders.\n"
    "\n"
    "- Pages takes PDF, Microsoft Word, EPUB, unformatted text, formatted text and Pages 09; "
    "Keynote takes PDF, Microsoft PowerPoint, HTML, QuickTime movie, slide images and Keynote "
    "09; Numbers takes PDF, Microsoft Excel, CSV and Numbers 09.\n"
    "- `options` takes the app's export options by name.\n"
    "- Pages options: title, author, genre, language, publisher, cover, fixed_layout, "
    "password, password_hint, image_quality (Good, Better, Best), include_comments, "
    "include_annotations.\n"
    "- Keynote options: compression_factor, image_format (JPEG, PNG, TIFF), movie_format "
    "(format360p to format2160p, native size), movie_codec, movie_framerate, export_style "
    "(IndividualSlides, SlideWithNotes, Handouts), all_stages, skipped_slides, borders, "
    "slide_numbers, date, raw_kpf, password, password_hint, include_comments, "
    "pdf_image_quality.\n"
    "- Numbers options: exclude_summary_worksheet, password, password_hint, image_quality, "
    "include_comments."
)
CLOSE = (
    "Closes a document Jarvis opened or created.\n"
    "\n"
    "- A document inside the write folders saves as it closes; any other document closes when "
    "it holds no changes.\n"
    "- Documents the owner opened stay open."
)
DELETE = "Moves a document inside the write folders to the Trash."
EDITS = {
    "Pages": (
        "pages_edit",
        "Edits a Pages document inside the write folders.",
        PagesEdit,
        (
            "The place of tables and items is page `page`, page 1 by default; `set_document` takes "
            "facing_pages.",
        ),
    ),
    "Keynote": (
        "keynote_edit",
        "Edits and plays a Keynote deck inside the write folders.",
        KeynoteEdit,
        (
            "A chart is `add_item` with item chart.",
            "The place of tables and items is slide `n`; `set_document` takes "
            "slide_numbers_showing, auto_loop, auto_play, auto_restart, maximum_idle_duration, "
            "width, height, theme and current_slide.",
        ),
    ),
    "Numbers": (
        "numbers_edit",
        "Edits a Numbers document inside the write folders.",
        NumbersEdit,
        (
            "The place of tables and items is `sheet`, the first by default; `set_table` also "
            "takes filtered, header_rows_frozen and header_columns_frozen; `set_document` takes "
            "active_sheet.",
        ),
    ),
}
"""Each app's edit tool: its name, first line, arguments and the lines on its own places."""
SHARED_NOTES = (
    "A merge stays inside the header rows, the header columns, the footer rows or the "
    "body; a write into a merged range lands in its top-left cell.",
    "Colours read like #FF8800.",
    "`iwork_save` keeps the edits.",
)
GUARD = 40000
"""The most characters of a document one read returns."""
MORE = "\n[The text continues at offset {end} of {total}.]"
TAKES = "the iWork tools take"


class IWorkTools:
    """The Pages, Keynote and Numbers tools, each document named by its path.

    `tools()` returns a fresh list of the ten tools. A document opens and reads once `readable`
    returns None for its path, the read rules every file tool follows. Creating, editing,
    saving, Save As, an export's target and a move to the Trash need `writable` to return None
    for each path they write, the write rules of the file tools; any other answer is the
    tool's reply. A read closes a document it opened itself once the content is read, and a
    path is taken as its real path in NFC. A move to the Trash, a password change and a
    password export run at once and log a line naming the action and the document; the password
    travels only as argv. The edit
    tools pass the shared table, item and document ops to `content` and the rest to the app's
    document class, and every media file they place passes `readable`. A slideshow belongs to
    the one show this set holds: `play start` records its deck, the other play actions and
    `play stop` act on that deck alone, and closing the deck stops the show. Reads end at `guard`
    characters.
    """

    def __init__(
        self,
        documents: IWorkDocuments,
        pages: PagesDocument,
        keynote: KeynoteDocument,
        numbers: NumbersDocument,
        content: IWorkContent,
        owner_label: str,
        readable: Callable[[str], str | None],
        writable: Callable[[str], str | None],
        guard: int = GUARD,
    ):
        self._documents = documents
        self._pages = pages
        self._keynote = keynote
        self._numbers = numbers
        self._content = content
        self._owner = owner_label
        self._readable = readable
        self._writable = writable
        self._guard = guard
        self._show = ""

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the iWork tools."""
        documents = {"Pages": self._pages, "Keynote": self._keynote, "Numbers": self._numbers}
        return [
            Tool("iwork_documents", DOCUMENTS, EMPTY_SCHEMA, Act.LOOK, self._list, reads=True),
            Tool("iwork_read", READ, Read, Act.LOOK, self._read, reads=True),
            Tool("iwork_create", CREATE, Create, Act.CHANGE, self._create),
            Tool("iwork_save", SAVE, Save, Act.CHANGE, self._save),
            Tool("iwork_export", EXPORT, Export, Act.CHANGE, self._export),
            Tool("iwork_close", CLOSE, Close, Act.CHANGE, self._close),
            Tool("iwork_delete", DELETE, Document, Act.JUDGED, self._delete),
            *(self._edit_tool(app, document) for app, document in documents.items()),
        ]

    def _edit_tool(
        self, app: str, document: PagesDocument | KeynoteDocument | NumbersDocument
    ) -> Tool:
        name, first, schema, places = EDITS[app]
        own = [row.help for row in OPERATIONS if row.apps == (app,) and row.help]
        shared = [row.help for row in OPERATIONS if row.name in SHARED and row.help]
        lines = [*own, *places, *shared, *SHARED_NOTES]
        description = first + "\n\n" + "\n".join(f"- {line}" for line in lines)
        return Tool(name, description, schema, Act.CHANGE, self._editor(app, document))

    async def _list(self, args: dict) -> str:
        lines = []
        for item in await self._documents.documents():
            if not item["path"] or self._readable(item["path"]) is not None:
                continue
            changed = ", unsaved changes" if item["modified"] else ""
            lines.append(f"{item['app']}: {item['name']} at {item['path']}{changed}")
        return "\n".join(lines) or "The open iWork documents you may read: none."

    async def _read(self, args: Read) -> str:
        path = real_path(args.path, TAKES)
        app = self._documents.app(path)
        checked_path(path, self._readable)
        held = self._documents.opened(path)
        await self._documents.open(path)
        try:
            if app.name == "Pages":
                content = await self._pages.read(path, args.section or 0)
            elif app.name == "Keynote":
                content = await self._keynote.read(path, args.first_slide, args.last_slide)
            else:
                content = await self._numbers.read(path, args.sheet, args.table, args.formulas)
            if args.items:
                content += "\n\n" + await self._content.outline(app, path)
        finally:
            if not held and self._documents.opened(path):
                await self._documents.close(path, "unmodified")
        return page(content, args.offset, self._guard, MORE)

    async def _create(self, args: Create) -> str:
        path = real_path(args.path, TAKES)
        self._documents.app(path)
        checked_path(path, self._new)
        name = await self._documents.create(path, args.template)
        return f"Created {name} at {path} and saved it; it stays open for edits."

    async def _save(self, args: Save) -> str:
        path = real_path(args.path, TAKES)
        self._documents.app(path)
        checked_path(path, self._writable)
        given = "password" in args.model_fields_set
        if args.remove_password and not given:
            return "remove_password takes password."
        if given:
            return await self._password(path, args)
        save_as = real_path(args.save_as, TAKES) if args.save_as else ""
        if save_as:
            if Path(save_as).suffix.lower() != Path(path).suffix.lower():
                return f"{save_as} takes the ending {Path(path).suffix} of the document."
            checked_path(save_as, self._new)
        await self._documents.open(path)
        await self._documents.save(path, save_as)
        return f"Saved {path} as {save_as}." if save_as else f"Saved {path}."

    async def _export(self, args: Export) -> str:
        path = real_path(args.path, TAKES)
        to = real_path(args.to, TAKES)
        app = self._documents.app(path)
        formats = FORMATS[app.name]
        if args.format not in formats:
            return f"{app.name} exports as {', '.join(formats)}."
        checked_path(path, self._readable)
        checked_path(to, self._new)
        options = args.options or {}
        secret = "password" in options
        if secret:
            logger.debug("iWork export with a password: path={} format={}", path, args.format)
        await self._documents.open(path)
        await self._documents.export(path, to, args.format, options)
        return f"Exported {path} as {args.format} to {to}{' with a password' if secret else ''}."

    async def _close(self, args: Close) -> str:
        path = real_path(args.path, TAKES)
        self._documents.app(path)
        if not self._documents.opened(path):
            return f"{path} stays open: {self._owner} opened it, and it is his to close."
        if self._show == path:
            await self._keynote.edit(path, "play", {"action": "stop"})
            self._show = ""
        if args.discard:
            saving = "no"
        elif self._writable(path) is None:
            saving = "yes"
        else:
            saving = "unmodified"
        await self._documents.close(path, saving)
        return f"Closed {path}" + (", changes dropped." if saving == "no" else ".")

    async def _delete(self, args: Document) -> str:
        path = real_path(args.path, TAKES)
        app = self._documents.app(path)
        checked_path(path, self._writable)
        if not os.path.exists(path):
            return f"{path} names a file that exists nowhere."
        logger.info("iWork move to the Trash: {} document {}", app.name, path)
        return await self._documents.trash(path)

    def _editor(
        self, name: str, document: PagesDocument | KeynoteDocument | NumbersDocument
    ) -> Callable[[TableAndItems], Awaitable[str]]:
        async def edit(args: PagesEdit | KeynoteEdit | NumbersEdit) -> str:
            path = real_path(args.path, TAKES)
            if self._documents.app(path).name != name:
                return f"{path} belongs to another app; this tool edits {name} documents."
            op = args.op
            missing = [key for key in REQUIRED[op] if key not in args.model_fields_set]
            if missing:
                return f"{op} takes {', '.join(missing)}."
            fields = args.model_dump(exclude_unset=True, exclude={"path", "op"})
            checked_path(path, self._writable)
            for media in [fields.get("file", ""), *fields.get("files", [])]:
                if media:
                    checked_path(real_path(media, TAKES), self._readable)
            await self._documents.open(path)
            if "file" in fields:
                fields["file"] = real_path(fields["file"], TAKES)
            if "files" in fields:
                fields["files"] = [real_path(media, TAKES) for media in fields["files"]]
            if op == "play":
                refusal = self._play(path, args.action)
                if refusal:
                    return refusal
            if op in SHARED:
                return await self._content.edit(self._documents.app(path), path, op, fields)
            return await document.edit(path, op, fields)

        return edit

    async def _password(self, path: str, args: Save) -> str:
        app = self._documents.app(path)
        await self._documents.open(path)
        remove = args.remove_password
        action = "removed from" if remove else "set on"
        logger.debug("iWork password {} the {} document {}", action, app.name, path)
        return await self._documents.password(path, args.password, args.hint, remove)

    def _play(self, path: str, action: str) -> str:
        if action == "start":
            self._show = path
            return ""
        if self._show != path:
            return f"{action} acts on a show you started from {path} with play start."
        if action == "stop":
            self._show = ""
        return ""

    def _new(self, path: str) -> str | None:
        reason = self._writable(path)
        if reason is None and os.path.exists(path):
            return f"{path} already exists; pick a free name."
        return reason
