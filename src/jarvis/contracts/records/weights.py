from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict


class Weights(BaseModel):
    """The model files of one engine, as the engine names them.

    Attributes:
        name: The name `jarvis fetch-models` takes.
        repo: The Hugging Face repository.
        folder: The folder a download fills; it exists once the weights are present.
        revision: The pinned revision of `repo`.
        cache: The Hugging Face cache a download fills; None fills `folder` itself.
        load: Loads the engine, which downloads its own files; None takes a snapshot of `repo`.
        needed: Whether the configuration uses the engine.
        missing: The line voice mode refuses to start with while `folder` is absent; None for
            an engine that downloads at its load.
    """

    model_config = ConfigDict(frozen=True)

    name: str
    repo: str
    folder: Path
    revision: str | None = None
    cache: Path | None = None
    load: Callable[[], None] | None = None
    needed: bool = True
    missing: str | None = None
