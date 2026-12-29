from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from jarvis.config.key_combination import KeyCombination

GLOBAL_KEY_NAMES = ("interrupt", "mute", "transcribe")
GLOBAL_KEYS = {
    "interrupt": "option+cmd+grave",
    "mute": "ctrl+cmd+m",
}


class UiConfig(BaseModel):
    """Terminal UI display settings.

    `mode` selects the brain view (`plate`) or the line UI (`lines`); a terminal that is no TTY
    always gets the line UI. `fps` caps the brain view's animation frame rate. `color_system`
    sets the colour depth of the brain view; `auto` picks true colour for terminals known to
    carry it and 256 colours for the rest. `global_keys` maps `interrupt`, `mute` and
    `transcribe` to key combinations (`ctrl`, `option`, `cmd`, `shift` and one key by physical
    position) that work in every app and keyboard layout; the defaults are Option+Command+`grave`
    (the key left of Z on an ISO keyboard) and Control+Command+M, and `transcribe` has no
    default, so transcription stays off until a key is bound; a map that holds some of the names
    registers those, and null switches them off. `typed_as_spoken` makes every typed line enter
    as a spoken turn of the owner: the framing and context lines of a voice turn, and the tool set
    of voice mode with `mute`, whose text-mode port records the request and does nothing else.
    """

    show_partials: bool
    status_line: bool
    mode: Literal["plate", "lines"]
    fps: Annotated[int, Field(ge=1, le=15)]
    color_system: Literal["auto", "truecolor", "256"]
    global_keys: dict[str, str] | None = Field(default_factory=lambda: dict(GLOBAL_KEYS))
    typed_as_spoken: bool = False

    @field_validator("global_keys")
    @classmethod
    def _combinations_parse(cls, keys: dict[str, str] | None) -> dict[str, str] | None:
        if keys is None:
            return None
        if not set(keys) <= set(GLOBAL_KEY_NAMES):
            raise ValueError("global_keys holds interrupt, mute and transcribe")
        for text in keys.values():
            KeyCombination.parse(text)
        return keys
