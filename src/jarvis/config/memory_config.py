from pydantic import BaseModel


class MemoryConfig(BaseModel):
    """Embedding model, recall size, retention and gist settings.

    `review_days` are the days after successive uses at which a gist is next reviewed. A recalled
    turn of an earlier conversation, an episode or fact from an earlier conversation, and a
    stance enter a turn's context only at a cosine of at least `past_min_cosine` to the turn.
    """

    embed_model: str
    embed_dim: int
    recall_k: int
    recall_budget_tokens: int
    past_min_cosine: float
    retention_base_h: float
    strength_cap: float
    gist_min_cosine: float
    gists_per_turn: int
    gist_budget_tokens: int
    gist_margin: float
    concept_gist_cap: int
    work_gist_cap: int
    gists_per_light_pass: int
    pages_per_task: int
    review_days: list[int]
