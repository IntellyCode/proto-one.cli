from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel

type AbsolutePath = Annotated[Path, AfterValidator(Path.resolve)]


class PathsConfig(BaseModel):
    """Filesystem locations of runtime state, model weights, configuration and the folder.

    Every path is absolute after validation: a relative path resolves against the process working
    directory, the project root from which `jarvis` reads `config/jarvis.yaml`.
    `wiki_dir` is the root folder Jarvis reads anywhere in. `wiki_sections` names the parts of it
    the heartbeat and the gist passes read on their own, with the wiki layout inside them; empty,
    they read nothing on their own. `folder_description` says in words what the folder holds.
    """

    data_dir: AbsolutePath
    models_dir: AbsolutePath
    config_dir: AbsolutePath
    wiki_dir: AbsolutePath
    wiki_sections: list[str] = []
    folder_description: str = ""
