import math

import numpy as np

from jarvis.config.lessons_config import LessonsConfig
from jarvis.contracts import Memory
from jarvis.lessons.observation_groups import ObservationGroups

DAY = 86_400.0
GROUPS = ObservationGroups(
    LessonsConfig(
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
)


def observed(
    memory_id: str,
    kind: str = "preference",
    polarity: str = "dislike",
    created_ts: float = 0.0,
    error_class: str | None = None,
) -> Memory:
    return Memory(
        id=memory_id,
        kind=kind,
        text=memory_id,
        attrs={"polarity": polarity, "error_class": error_class},
        importance=0.5,
        last_accessed_ts=0.0,
        created_ts=created_ts,
        valid_from=0.0,
        valid_to=None,
        supersedes_id=None,
        confidence=0.5,
        status="active",
        source_turn_ids=[],
        scope=None,
    )


def vector(cosine: float) -> np.ndarray:
    return np.array([cosine, math.sqrt(1 - cosine * cosine)], dtype=np.float32)


def test_close_observations_of_one_polarity_group():
    groups = GROUPS.groups(
        [observed("M-1"), observed("M-2")], np.stack([vector(1.0), vector(0.9)])
    )
    assert [[memory.id for memory in group] for group in groups] == [["M-1", "M-2"]]


def test_close_observations_of_opposite_polarity_stay_apart():
    groups = GROUPS.groups(
        [observed("M-1"), observed("M-2", polarity="like")],
        np.stack([vector(1.0), vector(0.9)]),
    )
    assert groups == []


def test_observations_further_apart_than_the_window_stay_apart():
    groups = GROUPS.groups(
        [observed("M-1"), observed("M-2", created_ts=31 * DAY)],
        np.stack([vector(1.0), vector(0.9)]),
    )
    assert groups == []


def test_two_mistakes_of_one_error_class_group_within_sixty_days():
    groups = GROUPS.groups(
        [
            observed("M-1", kind="lesson", error_class="wrong_number"),
            observed("M-2", kind="lesson", created_ts=50 * DAY, error_class="wrong_number"),
        ],
        np.stack([vector(1.0), vector(0.0)]),
    )
    assert [[memory.id for memory in group] for group in groups] == [["M-1", "M-2"]]


def test_the_error_class_other_groups_nothing():
    groups = GROUPS.groups(
        [
            observed("M-1", kind="lesson", error_class="other"),
            observed("M-2", kind="lesson", created_ts=10 * DAY, error_class="other"),
        ],
        np.stack([vector(1.0), vector(0.0)]),
    )
    assert groups == []


def test_a_chain_of_links_forms_one_group():
    groups = GROUPS.groups(
        [observed("M-1"), observed("M-2"), observed("M-3")],
        np.stack([vector(1.0), vector(0.866), vector(0.5)]),
    )
    assert [[memory.id for memory in group] for group in groups] == [["M-1", "M-2", "M-3"]]


def test_no_observations_give_no_groups():
    assert GROUPS.groups([], np.empty((0, 0))) == []
