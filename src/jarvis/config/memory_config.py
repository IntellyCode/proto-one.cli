from pydantic import BaseModel


class InjectionScanConfig(BaseModel):
    """The write-time scan of memories derived from other sources.

    `untrusted_sources` names the memory sources the scan covers; a memory of any other source is
    stored as written. `patterns` maps a category, such as `instruction` or `exfiltration`, to the
    regular expressions that category matches. A match stores the memory with
    `attrs.flagged = {category, pattern}` and logs a WARNING.
    """

    enabled: bool
    untrusted_sources: list[str]
    patterns: dict[str, list[str]]


class MemoryConfig(BaseModel):
    """Embedding model, recall size, retention, gist and provenance settings.

    `review_days` are the days after successive uses at which a gist is next reviewed. A recalled
    turn of an earlier conversation, an episode or fact from an earlier conversation, and a
    stance enter a turn's context only at a cosine of at least `past_min_cosine` to the turn.
    `source_weight` multiplies `kind_weight` in recall for each memory source, so the owner's
    words outrank rows derived from background reading. `injection_scan` holds the write-time
    pattern scan. `core_budget_tokens` is the token budget of the core memories in the session
    prompt. `recall_guard_items` caps the memories one turn injects.
    """

    embed_model: str
    embed_dim: int
    recall_k: int
    recall_budget_tokens: int
    recall_guard_items: int
    core_budget_tokens: int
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
    source_weight: dict[str, float]
    injection_scan: InjectionScanConfig
