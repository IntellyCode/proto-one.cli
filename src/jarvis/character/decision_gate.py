from jarvis.character.candidate_decision import CandidateDecision
from jarvis.character.consistency_check import DUEL_FAMILIES, ConsistencyCheck
from jarvis.character.taste_duel import Pair
from jarvis.character.trait_export import LIVE_STAGES
from jarvis.config.character_config import CharacterConfig
from jarvis.contracts import Trait

TEXT_OPS = frozenset({"adopt", "reword", "merge", "split"})
REVISION_OPS = frozenset({"reword", "strengthen", "weaken", "merge", "split"})
NEW_TRAIT_OPS = frozenset({"adopt", "split"})


class DecisionGate:
    """Returns the reason the character pass refuses one decision.

    `refusal` checks the decision against the trait it changes: the recognised feeling, the op
    that fits the trait's stage, a merge target among the live traits and the text each op
    carries. `gated` checks the weekly rate limits and, for a new trait of a duel family, the
    consistency check.

    Args:
        config: The character layer's settings.
        consistency: The held-out pair check.
    """

    def __init__(self, config: CharacterConfig, consistency: ConsistencyCheck) -> None:
        self._config = config
        self._consistency = consistency

    def refusal(
        self, trait: Trait, decision: CandidateDecision, after: dict[str, Trait]
    ) -> str | None:
        """Returns the reason `decision` is refused for `trait`, or None when it applies."""
        if decision.op == "decline":
            return None
        if decision.recognise == "neither":
            return "Recognised as neither a liking nor a dislike"
        if (decision.op == "adopt") != (trait.stage == "candidate"):
            return f"Op {decision.op} does not apply to a {trait.stage} trait"
        if decision.op == "merge":
            target = after.get(decision.target_id or "")
            if target is None or target.stage not in LIVE_STAGES or target is trait:
                return f"Merge target {decision.target_id} is no live trait"
            if trait.stage == "seed":
                return "A merge retires its source, and a seed stays until the owner retires it"
        texts = []
        if decision.op in TEXT_OPS:
            texts.append(decision.text)
        if decision.op == "split":
            texts.append(decision.split_text)
        for text in texts:
            if not text:
                return f"Op {decision.op} without a trait text"
        return None

    async def gated(
        self,
        trait: Trait,
        decision: CandidateDecision,
        pairs: list[Pair],
        job_id: str,
        revisions: int,
        new_traits: int,
        live: int,
    ) -> str | None:
        """Returns the reason the rate limits or the consistency check refuse `decision`."""
        limits = self._config.rate_limits
        if decision.op in NEW_TRAIT_OPS:
            if new_traits >= limits["max_new_traits_per_week"]:
                return "Rate limit: this week's new trait went to more pressure"
            if live >= limits["max_active_traits"]:
                return f"Rate limit: {live} live traits"
        if decision.op in REVISION_OPS:
            if revisions >= limits["max_revisions_per_week"]:
                return "Rate limit: this week's revisions went to more pressure"
        if decision.op == "adopt" and trait.family in DUEL_FAMILIES:
            predicted = [
                None
                if f"P{n}" not in decision.predictions
                else (a.id if decision.predictions[f"P{n}"] == "A" else b.id)
                for n, (a, b) in enumerate(pairs, 1)
            ]
            agreement = (
                await self._consistency.agreement(pairs, predicted, job_id) if pairs else 0
            )
            if not ConsistencyCheck.passes(agreement):
                return f"Consistency: {agreement} of {len(pairs)} held-out pairs predicted"
        return None
