from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel

type AbsolutePath = Annotated[Path, AfterValidator(Path.resolve)]


class PathsConfig(BaseModel):
    """Filesystem locations of runtime state, model weights, configuration and the folder.

    Every path is absolute after validation: a relative path resolves against the process working
    directory, the project root from which `jarvis` reads `config/jarvis.yaml`.
    `wiki_dir` is the root folder Jarvis reads anywhere in; the heartbeat finds the wikis inside it
    on its own. `folder_description` says in words what the folder holds.
    """

    data_dir: AbsolutePath
    models_dir: AbsolutePath
    config_dir: AbsolutePath
    wiki_dir: AbsolutePath
    folder_description: str = ""
