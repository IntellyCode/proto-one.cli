from typing import Any

import pytest

from jarvis.config.lessons_config import LessonsConfig
from jarvis.contracts import Memory
from jarvis.lessons.promotion_policy import PromotionPolicy

DAY = 86_400.0
POLICY = PromotionPolicy(
    LessonsConfig(
        explicit_promote_days=7, max_injected=12, max_injected_tokens=700, capture_budget_usd=0.5
    )
)


def memory(memory_id: str, **attrs: Any) -> Memory:
    return Memory(
        id=memory_id,
        kind="preference",
        text="text",
        attrs=attrs,
        importance=0.8,
        last_accessed_ts=0.0,
        created_ts=0.0,
        valid_from=0.0,
        valid_to=None,
        supersedes_id=None,
        confidence=0.8,
        status="active",
        source_turn_ids=[],
        scope=None,
    )


def case(
    evidence: list[tuple[bool, str | None]],
    stage: str = "candidate",
    explicit: bool = True,
    times_applied: int = 0,
    helpful: int = 0,
    harmful: int = 0,
) -> tuple[list[Memory], list[Memory]]:
    observations = [
        memory(f"M-o{i}", stage="observation", explicit=flag, relation=relation)
        for i, (flag, relation) in enumerate(evidence)
    ]
    rule = memory(
        "M-r",
        stage=stage,
        explicit=explicit,
        observation_ids=[observation.id for observation in observations],
        first_seen_ts=0.0,
        times_applied=times_applied,
        helpful=helpful,
        harmful=harmful,
    )
    return [rule], observations


CREATOR = (True, None)


@pytest.mark.parametrize(
    ("rules_and_observations", "days", "expected"),
    [
        (case([CREATOR, (True, "supports")]), 0, ("promote", "principle")),
        (case([CREATOR, (True, "violates")]), 1, None),
        (case([CREATOR, (False, "supports")]), 6, None),
        (case([CREATOR, (False, "supports")]), 7, ("promote", "principle")),
        (case([CREATOR, (True, "violates")]), 8, ("promote", "principle")),
        (case([CREATOR], times_applied=1), 8, ("promote", "principle")),
        (case([CREATOR]), 8, None),
        (case([CREATOR, (False, "supports"), (False, "contradicts")]), 8, None),
        (case([CREATOR, (True, "supports")], explicit=False), 8, None),
        (case([CREATOR], stage="principle", helpful=1, harmful=4), 0, ("demote", "candidate")),
        (case([CREATOR], stage="principle", helpful=1, harmful=3), 0, None),
        (case([CREATOR], stage="candidate", helpful=0, harmful=9), 0, None),
    ],
)
def test_stage_changes(rules_and_observations, days, expected):
    rules, observations = rules_and_observations
    changes = POLICY.changes(rules, observations, days * DAY)
    assert [(change.op, change.stage) for change in changes] == ([expected] if expected else [])
    if expected:
        [change] = changes
        assert change.rule_id == "M-r"
        assert change.observation_ids == [observation.id for observation in observations]


def test_promotion_sets_confidence_and_names_the_rule():
    rules, observations = case([CREATOR, (True, "supports")])
    [change] = POLICY.changes(rules, observations, 0.0)
    assert change.confidence == 0.9
    assert change.reason == "second explicit statement"
