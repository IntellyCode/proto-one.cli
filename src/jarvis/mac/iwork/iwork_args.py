"""The arguments of the iWork tools."""

from collections.abc import Callable
from typing import Annotated, Any, Literal

from pydantic import Field, PlainSerializer, WithJsonSchema, WrapValidator

from jarvis.mac.iwork.operations import names
from jarvis.tools import Args

PLAY_ACTIONS = (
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
)


def _as_given(value: Any, check: Callable[[Any], Any]) -> Any:
    check(value)
    return value


# Values that reach a script as the call wrote them, so a whole number stays whole.
_AS_WRITTEN = (WrapValidator(_as_given), PlainSerializer(lambda value: value))
Number = Annotated[float, *_AS_WRITTEN, WithJsonSchema({"type": "number"})]
Cell = Annotated[
    str | float | bool,
    *_AS_WRITTEN,
    WithJsonSchema({"type": ["string", "number", "boolean"]}),
]
Named = Annotated[dict, WithJsonSchema({"type": "object"})]


class Document(Args):
    """A document named by its path."""

    path: str = Field(
        description="The document's absolute file path, ending in .pages, .key or .numbers."
    )


class Read(Document):
    """What of a document to read."""

    section: int = Field(
        None, ge=1, description="Pages: the one section to read; every section by default."
    )
    first_slide: int = Field(
        1, ge=1, description="Keynote: the first slide to read; slide 1 by default."
    )
    last_slide: int = Field(
        0, ge=1, description="Keynote: the last slide to read; the deck's end by default."
    )
    sheet: str = Field("", description="Numbers: the one sheet to read.")
    table: str = Field("", description="Numbers: the one table to read.")
    formulas: bool = Field(
        False, description="Numbers: true to list each cell's formula under its table."
    )
    items: bool = Field(
        False,
        description="true to add every table and item of each page, slide or sheet, "
        "with each item's kind, number, position, size and text.",
    )
    offset: int = Field(
        0, ge=0, description="The character the text starts at, as a previous read gave it."
    )


class Create(Args):
    """A document to make."""

    path: str = Field(description="The new file's absolute path; a free name.")
    template: str = Field(
        "",
        description="The Pages or Numbers template, or Keynote theme, by name, such "
        "as Blank or White; the app's default when left out.",
    )


class Save(Document):
    """How to save a document."""

    save_as: str = Field(
        "", description="A new absolute path with the same ending, inside the write folders."
    )
    password: str = Field("", description="The password to set or remove.")
    hint: str = Field("", description="The hint that goes with a new password.")
    remove_password: bool = Field(False, description="true removes the password `password` names.")


class Export(Document):
    """What to export a document to."""

    to: str = Field(description="The new file's absolute path.")
    format: str = Field(description="One of the app's export formats.")
    options: Named = Field(None, description="Export options by name.")


class Close(Document):
    """How to close a document."""

    discard: bool = Field(
        False,
        description="true closes without saving and drops the changes; set it only "
        "when the owner asked to drop them.",
    )


class TableAndItems(Document):
    """The fields of the operations every app takes."""

    table: str = Field(None, description="The table's name; the place's first by default.")
    start: str = Field(None, description="set_cells: the top-left cell, like B2.")
    values: list[list[Cell]] = Field(None, description="set_cells: the rows of values.")
    range: str = Field(None, description="A range like A1:B3, or one cell like C2.")
    value: Cell = Field(None, description="set_range: the value of the range's top-left cell.")
    column: str = Field(None, description="A column's letter.")
    row: int = Field(None, ge=1, description="A row's number.")
    direction: Literal["ascending", "descending"] = None
    count: int = Field(None, ge=1, description="How many rows or columns.")
    height: Number = Field(None, description="row_height: points.")
    width: Number = Field(None, description="column_width: points.")
    name: str = Field(None, description="The new name of a table or sheet.")
    rows: int = Field(None, ge=1, description="add_table: rows.")
    columns: int = Field(None, ge=1, description="add_table: columns.")
    item: Literal[
        "text_item", "shape", "image", "line", "movie", "audio_clip", "chart", "group"
    ] = Field(None, description="The kind of item.")
    index: int = Field(
        None,
        ge=1,
        description="The item's number among its kind in the place, as iwork_read lists it.",
    )
    file: str = Field(None, description="add_item: the absolute path of a media file.")
    props: Named = Field(None, description="The properties to set, by name.")


class PagesFields(Document):
    """The fields of Pages' own operations."""

    op: Literal[names("Pages")]
    text: str = Field(None, description="The text to write.")
    find: str = Field(None, description="replace: the exact passage to swap.")
    tag: str = Field(None, description="The placeholder's tag.")
    new_tag: str = Field(None, description="retag_placeholder: the new tag.")
    section: int = Field(None, ge=1, description="set_section: its number.")
    paragraph: int = Field(None, ge=1, description="style: its number.")
    font: str = Field(None, description="style: a font name like Helvetica-Bold.")
    size: Number = Field(None, description="style: the size in points.")
    color: str = Field(None, description="style: a colour like #FF8800.")
    page: int = Field(None, ge=1, description="The page of tables and items.")


class KeynoteFields(Document):
    """The fields of Keynote's own operations."""

    op: Literal[names("Keynote")]
    n: int = Field(None, ge=1, description="The slide's number.")
    to: int = Field(None, ge=1, description="The target slide position.")
    layout: str = Field(None, description="A layout iwork_read lists.")
    title: str = Field(None, description="The slide's title.")
    body: str = Field(None, description="The slide's body text.")
    notes: str = Field(None, description="The slide's presenter notes.")
    skipped: bool = Field(None, description="true skips the slide in the show.")
    title_showing: bool = Field(None, description="Whether the title shows.")
    body_showing: bool = Field(None, description="Whether the body shows.")
    effect: str = Field(None, description="transition: the effect's name.")
    duration: Number = Field(None, description="transition: seconds it lasts.")
    delay: Number = Field(None, description="transition: seconds before it runs.")
    automatic: bool = Field(None, description="transition: whether it runs alone.")
    files: list[str] = Field(None, description="make_image_slides: absolute paths of images.")
    set_titles: bool = Field(
        None, description="make_image_slides: the file names become the titles."
    )
    action: Literal[PLAY_ACTIONS] = None


class NumbersFields(Document):
    """The fields of Numbers' own operations."""

    op: Literal[names("Numbers")]
    sheet: str = Field(None, description="The sheet's name; the first by default.")
    cell: str = Field(None, description="The cell to insert beside, like B3.")


class PagesEdit(TableAndItems, PagesFields):
    """One edit of a Pages document."""


class KeynoteEdit(TableAndItems, KeynoteFields):
    """One edit or play of a Keynote deck."""


class NumbersEdit(TableAndItems, NumbersFields):
    """One edit of a Numbers document."""
