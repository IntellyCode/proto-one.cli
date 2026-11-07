from jarvis.config.lessons_config import LessonsConfig
from jarvis.contracts import Memory
from jarvis.lessons.stage_change import StageChange

DAY_S = 86_400.0
PRINCIPLE_CONFIDENCE = 0.9
HARMFUL_MARGIN = 3


class PromotionPolicy:
    """The code rules that move rules between the candidate and principle stages.

    The evidence of a rule is the observations listed in its `attrs.observation_ids`. An evidence
    observation with relation `contradicts` contradicts the rule and every other one supports it;
    an explicit one with relation `supports`, or the observation that created the rule, states it.

    An explicit candidate becomes a principle at confidence 0.9 when it is stated a second time, or
    once `explicit_promote_days` have passed since its first observation with no contradicting
    observation and with one further supporting observation or one application. A principle with
    `harmful >= helpful + 3` returns to the candidate stage.
    """

    def __init__(self, config: LessonsConfig):
        self._promote_days = config.explicit_promote_days

    def changes(
        self, rules: list[Memory], observations: list[Memory], now: float
    ) -> list[StageChange]:
        """Returns the stage changes due at `now`.

        Args:
            rules: The active candidates and principles.
            observations: The active observations, which hold the evidence of `rules`.
            now: The current time.

        Returns:
            One change per rule that moves, in the order of `rules`.
        """
        by_id = {observation.id: observation for observation in observations}
        changes = []
        for rule in rules:
            attrs = rule.attrs
            evidence = [by_id[i] for i in attrs["observation_ids"] if i in by_id]
            evidence_ids = [observation.id for observation in evidence]
            if attrs["stage"] == "candidate" and attrs["explicit"]:
                reason = self._promotion_reason(attrs, evidence, now)
                if reason is not None:
                    changes.append(
                        StageChange(
                            rule_id=rule.id,
                            op="promote",
                            stage="principle",
                            confidence=PRINCIPLE_CONFIDENCE,
                            reason=reason,
                            observation_ids=evidence_ids,
                        )
                    )
            elif attrs["stage"] == "principle" and (
                attrs["harmful"] >= attrs["helpful"] + HARMFUL_MARGIN
            ):
                changes.append(
                    StageChange(
                        rule_id=rule.id,
                        op="demote",
                        stage="candidate",
                        confidence=rule.confidence,
                        reason=f"harmful {attrs['harmful']} >= helpful {attrs['helpful']} + 3",
                        observation_ids=evidence_ids,
                    )
                )
        return changes

    def _promotion_reason(
        self, attrs: dict, evidence: list[Memory], now: float
    ) -> str | None:
        relations = [observation.attrs["relation"] for observation in evidence]
        statements = sum(
            observation.attrs["explicit"] and observation.attrs["relation"] in (None, "supports")
            for observation in evidence
        )
        if statements >= 2:
            return "second explicit statement"
        if "contradicts" in relations or now - attrs["first_seen_ts"] < self._promote_days * DAY_S:
            return None
        if len(evidence) >= 2:
            return f"{self._promote_days} days without contradiction, with further support"
        if attrs["times_applied"] >= 1:
            return f"{self._promote_days} days without contradiction, applied without correction"
        return None
