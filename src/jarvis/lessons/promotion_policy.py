from datetime import datetime

from jarvis.config.lessons_config import LessonsConfig
from jarvis.contracts import Memory
from jarvis.lessons.rule_attrs import RuleAttrs
from jarvis.lessons.stage_change import StageChange

DAY_S = 86_400.0
PRINCIPLE_CONFIDENCE = 0.9
INFERRED_PRINCIPLE_CONFIDENCE = 0.7
INFERRED_PRINCIPLE_EXPLICIT_CONFIDENCE = 0.9
HARMFUL_MARGIN = 3


class PromotionPolicy:
    """The code rules that move rules between the candidate and principle stages and expire them.

    The evidence of a rule is the observations listed in its `attrs.observation_ids`. An evidence
    observation with relation `contradicts` contradicts the rule and every other one supports it;
    an explicit one with relation `supports`, or the observation that created the rule, states it.

    An explicit candidate becomes a principle at confidence 0.9 when it is stated a second time, or
    once `explicit_promote_days` have passed since its first observation with no contradicting
    observation and with one further supporting observation or one application. An inferred
    candidate becomes a principle once `inferred_min_support` supporting observations created
    within `inferred_window_days` come from `inferred_min_sessions` sessions, span at least
    `inferred_min_span_days` days and leave no open contradiction; its confidence is 0.7, or 0.9
    when an explicit observation supports it. An inferred candidate whose last support is older
    than `inferred_window_days` expires. A principle with `harmful >= helpful + 3` returns to the
    candidate stage.
    """

    def __init__(self, config: LessonsConfig) -> None:
        self._promote_days = config.explicit_promote_days
        self._inferred_window = config.inferred_window_days
        self._min_support = config.inferred_min_support
        self._min_sessions = config.inferred_min_sessions
        self._min_span = config.inferred_min_span_days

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
            attrs = RuleAttrs.of(rule)
            evidence = [by_id[i] for i in attrs.observation_ids if i in by_id]
            evidence_ids = [observation.id for observation in evidence]
            if attrs.stage == "candidate" and attrs.explicit:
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
            elif attrs.stage == "candidate":
                inferred = self._inferred_reason(attrs, evidence, now)
                if inferred is not None:
                    reason, confidence = inferred
                    changes.append(
                        StageChange(
                            rule_id=rule.id,
                            op="promote",
                            stage="principle",
                            confidence=confidence,
                            reason=reason,
                            observation_ids=evidence_ids,
                        )
                    )
                else:
                    expired = self._expiry_reason(attrs, now)
                    if expired is not None:
                        changes.append(
                            StageChange(
                                rule_id=rule.id,
                                op="retire",
                                stage="candidate",
                                confidence=rule.confidence,
                                reason=expired,
                                observation_ids=evidence_ids,
                            )
                        )
            elif attrs.stage == "principle" and (
                attrs.harmful >= attrs.helpful + HARMFUL_MARGIN
            ):
                changes.append(
                    StageChange(
                        rule_id=rule.id,
                        op="demote",
                        stage="candidate",
                        confidence=rule.confidence,
                        reason=f"harmful {attrs.harmful} >= helpful {attrs.helpful} + 3",
                        observation_ids=evidence_ids,
                    )
                )
        return changes

    def _promotion_reason(
        self, attrs: RuleAttrs, evidence: list[Memory], now: float
    ) -> str | None:
        observed = [RuleAttrs.of(observation) for observation in evidence]
        relations = [observation.relation for observation in observed]
        statements = sum(
            observation.explicit and observation.relation in (None, "supports")
            for observation in observed
        )
        if statements >= 2:
            return "second explicit statement"
        if "contradicts" in relations or now - attrs.first_seen_ts < self._promote_days * DAY_S:
            return None
        if len(evidence) >= 2:
            return f"{self._promote_days} days without contradiction, with further support"
        if attrs.times_applied >= 1:
            return f"{self._promote_days} days without contradiction, applied without correction"
        return None

    def _inferred_reason(
        self, attrs: RuleAttrs, evidence: list[Memory], now: float
    ) -> tuple[str, float] | None:
        if attrs.contradictions_open != 0:
            return None
        window_start = now - self._inferred_window * DAY_S
        supports = [
            observation
            for observation in evidence
            if RuleAttrs.of(observation).relation in (None, "supports")
            and observation.created_ts >= window_start
        ]
        if len(supports) < self._min_support:
            return None
        sessions = {session_key(observation) for observation in supports}
        if len(sessions) < self._min_sessions:
            return None
        span = (max(o.created_ts for o in supports) - min(o.created_ts for o in supports)) / DAY_S
        if span < self._min_span:
            return None
        confidence = (
            INFERRED_PRINCIPLE_EXPLICIT_CONFIDENCE
            if any(RuleAttrs.of(observation).explicit for observation in supports)
            else INFERRED_PRINCIPLE_CONFIDENCE
        )
        reason = (
            f"{len(supports)} supporting observations over {len(sessions)} sessions and "
            f"{round(span)} days"
        )
        return reason, confidence

    def _expiry_reason(self, attrs: RuleAttrs, now: float) -> str | None:
        last_support_ts = attrs.last_support_ts
        if last_support_ts is None:
            return None
        silent_days = (now - last_support_ts) / DAY_S
        if silent_days > self._inferred_window:
            return f"no support for {round(silent_days)} days"
        return None


def session_key(observation: Memory) -> str:
    """Returns the conversation an observation belongs to, or its local date when it has none."""
    conversation_id = RuleAttrs.of(observation).conversation_id
    if conversation_id is not None:
        return conversation_id
    return datetime.fromtimestamp(observation.created_ts).date().isoformat()
