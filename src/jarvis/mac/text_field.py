from typing import Any

from pydantic import BaseModel, ConfigDict


class TextField(BaseModel):
    """The field that holds the focus in the app in front, for text to go into.

    `app`, `bundle_id` and `pid` name the app; `element` is the focused Accessibility element,
    None where the app reports none; `replaces` says whether the element's selected text takes a
    set, so text goes in place of text there. The same field read twice compares equal.
    """

    model_config = ConfigDict(frozen=True)

    app: str
    bundle_id: str
    pid: int
    element: Any
    replaces: bool
