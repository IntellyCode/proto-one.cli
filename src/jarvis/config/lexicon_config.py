from pydantic import BaseModel, PositiveFloat

from jarvis.config.paths_config import AbsolutePath


class LexiconConfig(BaseModel):
    """Lexicon seed file, matching thresholds and weights, and curation rules.

    A relative `seed` resolves against the process working directory. `curate_budget_usd` caps
    one curation session in USD. The filler words come from `words.filler`.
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
    max_active: int
    evidence_confidence: float
    accept_conversations: int
    accept_confidence: float
    retire_undos: int
    alias_max_words: int
    alias_min_letters: int
    alias_max_distance: float
    terms_line_tokens: int
    curate_budget_usd: PositiveFloat
