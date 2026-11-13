from datetime import datetime
from typing import Any

import pytest

from jarvis.config.lessons_config import LessonsConfig
from jarvis.contracts import Memory
from jarvis.lessons.promotion_policy import PromotionPolicy

DAY = 86_400.0
CONFIG = LessonsConfig(
    explicit_promote_days=7,
    capture_budget_usd=0.5,
    nightly_budget_usd=0.5,
    weekly_budget_usd=1.0,
    inferred_window_days=60,
    inferred_min_support=3,
    inferred_min_sessions=2,
    inferred_min_span_days=3,
    cluster_cosine=0.8,
    cluster_window_days=30,
    error_class_window_days=60,
    merge_cosine=0.85,
    violation_window_days=14,
    violation_weight=3.0,
)
POLICY = PromotionPolicy(CONFIG)


def memory(memory_id: str, created_ts: float = 0.0, **attrs: Any) -> Memory:
    return Memory(
        id=memory_id,
        kind="preference",
        text="text",
        attrs=attrs,
        importance=0.8,
        last_accessed_ts=0.0,
        created_ts=created_ts,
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


def inferred_case(
    supports: list[tuple[float, bool, str | None, str | None]],
    last_support_ts: float = 0.0,
    contradictions_open: int = 0,
) -> tuple[list[Memory], list[Memory]]:
    observations = [
        memory(
            f"M-o{i}",
            created_ts=created_ts,
            stage="observation",
            explicit=explicit,
            relation=relation,
            conversation_id=conversation_id,
        )
        for i, (created_ts, explicit, relation, conversation_id) in enumerate(supports)
    ]
    rule = memory(
        "M-r",
        stage="candidate",
        explicit=False,
        observation_ids=[observation.id for observation in observations],
        first_seen_ts=min(observation.created_ts for observation in observations),
        last_support_ts=last_support_ts,
        contradictions_open=contradictions_open,
        times_applied=0,
        helpful=0,
        harmful=0,
    )
    return [rule], observations


def test_an_inferred_candidate_with_three_supports_over_two_sessions_and_three_days_becomes_a_principle():  # noqa: E501
    rules, observations = inferred_case(
        [(0.0, False, None, "C-1"), (3 * DAY, False, "supports", "C-2"),
         (3 * DAY, False, None, "C-2")]
    )
    [change] = POLICY.changes(rules, observations, 10 * DAY)
    assert (change.op, change.stage, change.confidence) == ("promote", "principle", 0.7)
    assert change.reason == "3 supporting observations over 2 sessions and 3 days"


def test_explicit_support_raises_an_inferred_promotion_to_point_nine():
    rules, observations = inferred_case(
        [(0.0, False, None, "C-1"), (3 * DAY, True, "supports", "C-2"),
         (3 * DAY, False, None, "C-2")]
    )
    [change] = POLICY.changes(rules, observations, 10 * DAY)
    assert (change.op, change.confidence) == ("promote", 0.9)


def test_supports_from_one_session_keep_it_a_candidate():
    rules, observations = inferred_case(
        [(0.0, False, None, "C-1"), (3 * DAY, False, None, "C-1"),
         (3 * DAY, False, None, "C-1")]
    )
    assert POLICY.changes(rules, observations, 10 * DAY) == []


def test_supports_within_two_days_keep_it_a_candidate():
    rules, observations = inferred_case(
        [(0.0, False, None, "C-1"), (DAY, False, None, "C-2"),
         (2 * DAY, False, None, "C-2")]
    )
    assert POLICY.changes(rules, observations, 10 * DAY) == []


def test_an_open_contradiction_keeps_it_a_candidate():
    rules, observations = inferred_case(
        [(0.0, False, None, "C-1"), (3 * DAY, False, None, "C-2"),
         (3 * DAY, False, None, "C-2")],
        contradictions_open=1,
    )
    assert POLICY.changes(rules, observations, 10 * DAY) == []


def test_an_inferred_candidate_without_support_for_sixty_days_expires():
    rules, observations = inferred_case([(0.0, False, None, "C-1")])
    [change] = POLICY.changes(rules, observations, 61 * DAY)
    assert (change.op, change.stage) == ("retire", "candidate")
    assert change.reason == "no support for 61 days"


def test_an_observation_without_a_conversation_counts_its_date_as_the_session():
    first = datetime(2026, 11, 1, 12).timestamp()
    fourth = datetime(2026, 11, 4, 12).timestamp()
    rules, observations = inferred_case(
        [(first, False, None, None), (fourth, False, None, None),
         (fourth + 3600, False, None, None)]
    )
    [change] = POLICY.changes(rules, observations, datetime(2026, 11, 10, 12).timestamp())
    assert (change.op, change.reason) == (
        "promote",
        "3 supporting observations over 2 sessions and 3 days",
    )
