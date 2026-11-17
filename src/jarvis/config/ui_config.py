from typing import Annotated, Literal

from pydantic import BaseModel, Field


class UiConfig(BaseModel):
    """Terminal UI display settings.

    `mode` selects the brain view (`plate`) or the line UI (`lines`); a terminal that is no TTY
    always gets the line UI. `fps` caps the brain view's animation frame rate. `color_system`
    sets the colour depth of the brain view; `auto` picks true colour for terminals known to
    carry it and 256 colours for the rest.
    """

    show_partials: bool
    status_line: bool
    mode: Literal["plate", "lines"]
    fps: Annotated[int, Field(ge=1, le=15)]
    color_system: Literal["auto", "truecolor", "256"]
