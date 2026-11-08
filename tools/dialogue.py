from pathlib import Path

import yaml
from pydantic import BaseModel

DEFAULT_GAP_S = 5.0


class Dialogue(BaseModel):
    """The scripted turns of one dialogue and the pause between them.

    A script file is a YAML or JSON mapping with `turns` and `gap`, or a bare list of turns that
    relies on the gap given on the command line. A turn is one line of text sent to Jarvis.
    """

    turns: list[str]
    gap: float

    @classmethod
    def load(cls, path: Path, gap: float | None = None) -> "Dialogue":
        """Loads the script at `path`; `gap` replaces the one in the file when given."""
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            data = {"turns": data}
        data = dict(data)
        data.setdefault("gap", DEFAULT_GAP_S if gap is None else gap)
        dialogue = cls.model_validate(data)
        return dialogue if gap is None else dialogue.model_copy(update={"gap": gap})

    @classmethod
    def from_say(cls, say: list[str], gap: float) -> "Dialogue":
        """Builds a dialogue from the lines given on the command line."""
        return cls(turns=say, gap=gap)
