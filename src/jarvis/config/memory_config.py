from pydantic import BaseModel, PositiveFloat

from jarvis.config.injection_scan_config import InjectionScanConfig


class MemoryConfig(BaseModel):
    """Embedding model, recall size, stability, gist and provenance settings.

    `review_days` are the days after successive uses at which a gist is next reviewed. A recalled
    turn of an earlier conversation, an episode or fact from an earlier conversation, and a
    stance enter a turn's context only at a cosine of at least `past_min_cosine` to the turn.
    `source_weight` multiplies `kind_weight` in recall for each memory source, so the owner's
    words outrank rows derived from background reading. `injection_scan` holds the write-time
    pattern scan. `core_budget_tokens` is the token budget of the core memories in the session
    prompt. `recall_guard_items` caps the memories one turn injects. `initial_stability_days` is
    the stability of a new memory, in days; a new fact stays in the core this long.
    `stability_guard_days` is the runaway guard on stability. A fact enters the core while its
    retrievability is at least `core_min_retrievability`; a fact or episode archives once its
    retrievability falls below `archive_below_retrievability`.
    """

    embed_model: str
    recall_k: int
    recall_budget_tokens: int
    recall_guard_items: int
    core_budget_tokens: int
    past_min_cosine: float
    initial_stability_days: PositiveFloat
    stability_guard_days: PositiveFloat
    core_min_retrievability: float
    archive_below_retrievability: float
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
