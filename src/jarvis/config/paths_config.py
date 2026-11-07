from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel

type AbsolutePath = Annotated[Path, AfterValidator(Path.resolve)]


class PathsConfig(BaseModel):
    """Filesystem locations of runtime state, model weights, configuration and the wiki.

    Every path is absolute after validation: a relative path resolves against the process working
    directory, the project root from which `jarvis` reads `config/jarvis.yaml`.
    `folder_description` says in words what the folder at `wiki_dir` holds.
    """

    data_dir: AbsolutePath
    models_dir: AbsolutePath
    config_dir: AbsolutePath
    wiki_dir: AbsolutePath
    wiki_sections: list[str]
    folder_description: str
