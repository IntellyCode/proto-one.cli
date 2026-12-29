"""The arguments of the Safari tools."""

from typing import Literal

from pydantic import Field

from jarvis.mac.tool_reply import Limit
from jarvis.tools import SHOWN, Args
from jarvis.tools.send_approval import CONFIRM

TAB = (
    "The tab as window:tab, as safari_tabs lists it, for example 4821:2. Left out, the tab "
    "Safari's front window shows."
)


class Tab(Args):
    """A tab named."""

    tab: str = Field("", description=TAB)


class NamedTab(Args):
    """A tab the call must name."""

    tab: str = Field(description=TAB)


class Read(Tab):
    """What of a page to read."""

    max_chars: int = Field(
        20000,
        ge=1,
        le=100000,
        description="The most characters of page text to return; 20000 by default.",
        json_schema_extra=SHOWN,
    )
    source: bool = Field(
        False, description="True returns the page's HTML source in place of its text."
    )
    save_to: str = Field(
        "", description="The absolute path of a new .html file that receives the source."
    )


class Links(Tab):
    """How many links to list."""

    limit: Limit = 50


class Pick(Tab):
    """The elements of a page that match."""

    selector: str = Field("", description="A CSS selector the element matches.")
    text: str = Field(
        "", description="Words the element's visible text, value, label or placeholder holds."
    )


class Find(Pick):
    """Which elements to list."""

    limit: Limit = 50


class Element(Pick):
    """One of the elements that match."""

    n: int = Field(
        0,
        ge=0,
        description="Which of the matching elements, counted from 0, as safari_find numbers them.",
        json_schema_extra=SHOWN,
    )


class Scroll(Element):
    """Where to scroll."""

    to: Literal["top", "bottom"] = Field("", description="An end of the page.")
    by: int = Field(0, description="Pixels to scroll, positive downward.")


class Send(Element):
    """An element whose click or submit sends a form."""

    confirm: str = Field("", description=CONFIRM["description"])


class Fill(Element):
    """A value for a field."""

    value: str = Field(description="The value to put in the field.")


class Upload(Element):
    """A file for a page."""

    path: str = Field(description="The absolute path of the file.")
    selector: str = Field(
        "",
        description="A CSS selector for the file input or the drop zone; `input[type=file]` by "
        "default.",
    )


class Bookmarks(Args):
    """What to find among the bookmarks."""

    query: str = Field("", description="Words the bookmark holds; left out, every bookmark.")
    limit: Limit = 50


class Open(Tab):
    """What to open, and where it goes."""

    url: str = Field("", description="The full address, https:// included.")
    search: str = Field("", description="The words to search the web for.")
    path: str = Field("", description="The absolute path of a local file.")
    to: Literal["tab", "reading_list", "mail"] = Field(
        "tab", description="Where the page goes; a new tab by default.", json_schema_extra=SHOWN
    )
    title: str = Field("", description="The reading list item's title.")
    preview: str = Field("", description="The reading list item's preview text.")
    wait: float = Field(
        0,
        ge=0,
        le=30,
        description="Seconds to wait for the page to finish loading before the answer comes back.",
    )


class Navigate(NamedTab):
    """Where a tab goes."""

    url: str = Field("", description="The full address, https:// included.")
    show: bool = Field(False, description="True makes the tab the one its window shows.")
    to_window: int = Field(
        None,
        description="The id of the window that receives the tab, as safari_tabs lists the windows.",
    )
    wait: float = Field(
        0,
        ge=0,
        le=30,
        description="Seconds to wait for the page to finish loading before the answer comes back.",
    )


class Close(NamedTab):
    """A tab, or its window."""

    window: bool = Field(False, description="True closes the tab's whole window.")


class Script(Tab):
    """JavaScript for a page."""

    code: str = Field(description="The JavaScript to run in the page.")
