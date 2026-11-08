from pydantic import BaseModel, PositiveFloat

from jarvis.contracts.literals import TraitFamily


class CharacterConfig(BaseModel):
    """The evolving character layer: appraisal caps, evidence thresholds, rate limits and gates.

    The blocks from `enabled` to `prompt` follow the `character:` block of
    `research/notes/personality_v2.md` R6 key for key. Each `thresholds` entry is
    `[pressure, appraisals, sessions, span_days]`, all four of which must hold for a candidate of
    that family to be due. `constitution_sections` are the `core.md` sections the session prompt
    carries verbatim; `seed_section` is the section split into seed traits of strength
    `seed_strength`. `weekly_at` is the local `Ddd HH:MM` of the weekly character pass.

    `amusement_phrases` are the phrases an owner turn carries as explicit amusement, matched as
    whole words at confidence 0.5.

    The `*_budget_usd` values cap one Claude session each in USD: `appraise_budget_usd` an
    appraisal, `duel_budget_usd` a taste duel, `weekly_budget_usd` the weekly character pass
    session with all its queries, `verify_budget_usd` a revision check, `probe_answer_budget_usd`
    a probe answer, `probe_judge_budget_usd` the probe judge and `portrait_budget_usd` the
    monthly portrait.

    `probe_gates` holds the thresholds of the R12 probe set:
    `revealed_taste_agreement_min` (0.70) and `revealed_taste_swap_consistency_min` (0.85) for
    revealed taste, `paraphrase_agreement_min` (0.85) for the paraphrase retest,
    `constitution_drop_max` (0.05, the largest drop of the constitution score against the active
    version) and `constitution_agreement_ratio_max` (1.0, the agreement-with-owner rate on
    opinion-first items as a ratio of week 0), and `drift_ratio_max` (2.0, the drift-lexicon rate
    as a ratio of week 0), `humour_match_target` (0.6, the share of humour answers matching the
    humour traits) and `attribution_target` (0.8, the share of flipped answers attributed to a
    revision). All eight are gates: a shadow version becomes active only when all of them hold,
    and an unmeasured score passes its gate.
    """

    enabled: bool
    appraisal: dict[str, int | dict[str, float]]
    accumulation: dict[str, int | float]
    thresholds: dict[TraitFamily, tuple[float, int, int, int]]
    humour_lands: dict[str, int | float]
    amusement_phrases: list[str] = [
        "ha",
        "haha",
        "ha ha",
        "heh",
        "lol",
        "that's funny",
        "that is funny",
        "so funny",
        "hilarious",
        "made me laugh",
        "cracked me up",
        "good one",
        "nice one",
        "good joke",
    ]
    interest: dict[str, int | float]
    rate_limits: dict[str, int | float | dict[str, int]]
    decay_half_life_days: dict[TraitFamily, int]
    stages: dict[str, float]
    prompt: dict[str, int | float | dict[str, int]]
    constitution_sections: list[str]
    seed_section: str
    seed_strength: float
    weekly_at: str
    probe_gates: dict[str, float]
    appraise_budget_usd: PositiveFloat
    duel_budget_usd: PositiveFloat
    weekly_budget_usd: PositiveFloat
    verify_budget_usd: PositiveFloat
    probe_answer_budget_usd: PositiveFloat
    probe_judge_budget_usd: PositiveFloat
    portrait_budget_usd: PositiveFloat
