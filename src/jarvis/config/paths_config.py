from pathlib import Path
from typing import Annotated

from pydantic import AfterValidator, BaseModel

from jarvis.config.sessions_config import HomePath

PROJECT = Path(__file__).parents[3]

type AbsolutePath = Annotated[Path, AfterValidator(lambda path: (PROJECT / path).resolve())]


class PathsConfig(BaseModel):
    """Filesystem locations of runtime state, model weights, configuration and the folder.

    Every path is absolute after validation: a relative path resolves against the project folder.
    `wiki_dir` takes `~` for the home folder and is the root folder Jarvis reads anywhere in;
    the heartbeat finds the wikis inside it on its own.
    """

    data_dir: AbsolutePath
    models_dir: AbsolutePath
    config_dir: AbsolutePath
    wiki_dir: HomePath
