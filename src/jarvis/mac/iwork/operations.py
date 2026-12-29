"""Every operation of `pages_edit`, `keynote_edit` and `numbers_edit`, one row each.

The order of the rows is the order of each tool's `op` choices and of its description's lines.
"""

from typing import NamedTuple

PAGES = ("Pages",)
KEYNOTE = ("Keynote",)
NUMBERS = ("Numbers",)
EVERY = ("Pages", "Keynote", "Numbers")


class Operation(NamedTuple):
    """One operation.

    Attributes:
        name: The `op` a call names.
        apps: The apps whose edit tool takes it.
        required: The fields a call gives with it.
        help: One line of the description, on the first operation the line tells of.
    """

    name: str
    apps: tuple[str, ...]
    required: tuple[str, ...]
    help: str = ""


OPERATIONS = (
    Operation(
        "append",
        PAGES,
        ("text",),
        "`append` adds `text` as a new paragraph at the end; `replace` swaps the one passage "
        "matching `find` exactly, inside one paragraph, for `text` and keeps the rest of the "
        "document as it stands; `set_body` writes the whole body in the body style.",
    ),
    Operation("replace", PAGES, ("find", "text")),
    Operation("set_body", PAGES, ("text",)),
    Operation(
        "fill_placeholder",
        PAGES,
        ("tag", "text"),
        "`fill_placeholder` fills the template placeholder `tag` with `text`; "
        "`retag_placeholder` renames placeholder `tag` to `new_tag`.",
    ),
    Operation(
        "set_section",
        PAGES,
        ("section", "text"),
        "`set_section` writes `text` as section `section`'s body; `set_page` writes `text` as "
        "page `page`'s body.",
    ),
    Operation("set_page", PAGES, ("page", "text")),
    Operation("retag_placeholder", PAGES, ("tag", "new_tag")),
    Operation(
        "style",
        PAGES,
        ("paragraph",),
        "`style` sets paragraph `paragraph`'s `font`, `size` and `color`.",
    ),
    Operation(
        "add_slide",
        KEYNOTE,
        (),
        "`add_slide` appends a slide in `layout` with any of `title`, `body` and `notes`; "
        "`set_slide` changes slide `n`'s `layout`, `title`, `body`, `notes`, `skipped`, "
        "`title_showing` and `body_showing`.",
    ),
    Operation("set_slide", KEYNOTE, ("n",)),
    Operation(
        "remove_slide",
        KEYNOTE,
        ("n",),
        "`remove_slide` removes slide `n`; `duplicate_slide` copies slide `n` after slide `to` "
        "(itself by default); `move_slide` moves slide `n` to position `to`.",
    ),
    Operation("duplicate_slide", KEYNOTE, ("n",)),
    Operation("move_slide", KEYNOTE, ("n", "to")),
    Operation(
        "transition",
        KEYNOTE,
        ("n", "effect"),
        "`transition` sets slide `n`'s `effect`, such as dissolve or push, with `duration`, "
        "`delay` and `automatic`, true or false.",
    ),
    Operation(
        "make_image_slides",
        KEYNOTE,
        ("files",),
        "`make_image_slides` adds one slide per image of `files`, with `set_titles` and `layout`.",
    ),
    Operation(
        "play",
        KEYNOTE,
        ("action",),
        "`play` runs `action` start (from slide `n`), next, previous, stop, show_slide_switcher, "
        "hide_slide_switcher, move_slide_switcher_forward, move_slide_switcher_backward, "
        "cancel_slide_switcher or accept_slide_switcher.",
    ),
    Operation(
        "add_sheet",
        NUMBERS,
        ("name",),
        "`add_sheet` adds the sheet `name`, `delete_sheet` deletes `sheet`, `rename_sheet` names "
        "`sheet` `name`.",
    ),
    Operation("delete_sheet", NUMBERS, ("sheet",)),
    Operation("rename_sheet", NUMBERS, ("sheet", "name")),
    Operation(
        "transpose",
        NUMBERS,
        (),
        "On a table, `transpose` swaps rows and columns, `remove` removes `row` or `column`, and "
        "`add_row_above`, `add_row_below`, `add_column_before` and `add_column_after` insert "
        "beside `cell`.",
    ),
    Operation("remove", NUMBERS, ()),
    Operation("add_row_above", NUMBERS, ("cell",)),
    Operation("add_row_below", NUMBERS, ("cell",)),
    Operation("add_column_before", NUMBERS, ("cell",)),
    Operation("add_column_after", NUMBERS, ("cell",)),
    Operation(
        "add_table",
        EVERY,
        ("name", "rows", "columns"),
        "Every app takes the shared table ops on the place's first table, or on `table`: "
        "`add_table` (`name`, `rows`, `columns`), `delete_table`, `set_table` (`props`: name, "
        "row_count, column_count, header_row_count, header_column_count, footer_row_count), "
        "`set_cells` (`values`, rows of values from cell `start` on; a text starting with = enters "
        "a formula), `set_range` (`range`, `value` for its top-left cell, `props`: format, "
        "font_name, font_size, text_color, background_color, alignment, vertical_alignment, "
        "text_wrap), `merge`, `unmerge`, `clear` (`range`) and `sort` (`column` letter, "
        "`direction`, `range` of rows).",
    ),
    Operation("delete_table", EVERY, ()),
    Operation("set_table", EVERY, ("props",)),
    Operation("set_cells", EVERY, ("start", "values")),
    Operation("set_range", EVERY, ("range",)),
    Operation("merge", EVERY, ("range",)),
    Operation("unmerge", EVERY, ("range",)),
    Operation("clear", EVERY, ("range",)),
    Operation("sort", EVERY, ("column", "direction")),
    Operation(
        "add_rows",
        EVERY,
        ("count",),
        "Row and column ops: `add_rows` and `add_columns` (`count`), `delete_rows` (`row`, "
        "`count`), `delete_columns` (`column`, `count`), `row_height` (`row`, `height`) and "
        "`column_width` (`column`, `width`).",
    ),
    Operation("add_columns", EVERY, ("count",)),
    Operation("delete_rows", EVERY, ("row",)),
    Operation("delete_columns", EVERY, ("column",)),
    Operation("row_height", EVERY, ("row", "height")),
    Operation("column_width", EVERY, ("column", "width")),
    Operation(
        "add_item",
        EVERY,
        ("item",),
        "Item ops: `add_item` (`item`, `props`: position as [x, y], width, height, rotation, "
        "opacity, locked, text, font, size, color, description, reflection_showing, "
        "reflection_value; `file` for an image, movie or audio clip), `set_item` and `delete_item` "
        "(`item`, `index`, `props`).",
    ),
    Operation("set_item", EVERY, ("item", "props")),
    Operation("delete_item", EVERY, ("item",)),
    Operation(
        "set_document",
        EVERY,
        ("props",),
        "`set_document` (`props`) sets the document's properties.",
    ),
)
REQUIRED = {operation.name: operation.required for operation in OPERATIONS}
SHARED = frozenset(operation.name for operation in OPERATIONS if operation.apps == EVERY)


def names(app: str) -> tuple[str, ...]:
    """Returns the operations the edit tool of `app` takes."""
    return tuple(operation.name for operation in OPERATIONS if app in operation.apps)
