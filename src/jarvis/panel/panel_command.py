from typing import Literal

from pydantic import BaseModel

PanelKind = Literal["web", "picture", "model"]


class PanelCommand(BaseModel):
    """One command from Jarvis to the panel helper, sent as one JSON line.

    `op` is `show` (load `file` into the panel `panel`, creating it, and bring it front),
    `release` (close it and drop its view and page; Jarvis keeps the content and draws it again on
    a later `show`) or `quit`. `seq` numbers the command; the answer carries the same `seq`. `root`
    is the folder a page may read. `kind` is `web` for a page or a PDF, `picture` for the viewer
    page around a picture, and `model` for an STL. `frame` is the content rectangle
    `[x, y, width, height]` a new panel opens in; an empty `frame` places it by the screen.
    """

    op: Literal["show", "release", "quit"]
    seq: int
    panel: str = ""
    title: str = ""
    kind: PanelKind = "web"
    file: str = ""
    root: str = ""
    frame: list[float] = []
