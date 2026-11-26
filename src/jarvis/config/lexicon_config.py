from pydantic import BaseModel

from jarvis.config.paths_config import AbsolutePath


class LexiconConfig(BaseModel):
    """The lexicon seed file and the matching thresholds and weights.

    A relative `seed` resolves against the project folder.
    """

    enabled: bool
    seed: AbsolutePath
    max_window: int
    min_chars: int
    threshold: float
    common_threshold: float
    max_spelling: float
    margin: float
    w_spell: float
    w_sound: float
    same_first_sound: bool
