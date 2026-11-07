from datetime import datetime

import pytest

from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.contracts import HumanState
from jarvis.heartbeat.admission_policy import AdmissionPolicy
from tests.heartbeat.samples import human

LOCAL = datetime(2026, 11, 6, 14, 0)
NOW = LOCAL.timestamp()
MIN = 60.0


@pytest.fixture
def policy(config) -> AdmissionPolicy:
    return AdmissionPolicy(config.heartbeat)


def decide(
    policy: AdmissionPolicy,
    local: datetime = LOCAL,
    last_turn_ts: float | None = None,
    human: HumanState | None = None,
    budget_ok: bool = True,
    last_tick_ts: float | None = None,
    backoff: int = 1,
    conversation_open: bool = False,
    last_user_turn_ts: float | None = None,
):
    return policy.decide(
        local.timestamp(),
        local,
        last_turn_ts,
        last_user_turn_ts,
        human,
        budget_ok,
        last_tick_ts,
        backoff,
        conversation_open,
    )


def test_first_tick_is_admitted(policy: AdmissionPolicy):
    admission = decide(policy, human=human(True))
    assert admission.admit
    assert admission.next_check_s == 20 * MIN


def test_quiet_hours_reject_until_their_end(policy: AdmissionPolicy):
    admission = decide(policy, local=datetime(2026, 11, 6, 23, 30))
    assert (admission.admit, admission.reason) == (False, "quiet hours")
    assert admission.next_check_s == 8.5 * 3600


def test_open_conversation_rejects(policy: AdmissionPolicy):
    admission = decide(policy, conversation_open=True)
    assert (admission.admit, admission.reason) == (False, "conversation open")


@pytest.mark.parametrize(("minutes_ago", "admit"), [(4.0, False), (6.0, True)])
def test_turn_within_five_minutes_rejects(policy: AdmissionPolicy, minutes_ago: float, admit: bool):
    admission = decide(policy, last_turn_ts=NOW - minutes_ago * MIN)
    assert admission.admit is admit
    if not admit:
        assert admission.reason == "recent turn"
        assert admission.next_check_s == pytest.approx(1 * MIN)


@pytest.mark.parametrize(
    ("state", "backoff", "interval_min"),
    [
        (human(True), 1, 20),
        (human(True), 2, 40),
        (human(True), 4, 80),
        (human(False), 1, 60),
        (None, 1, 60),
        (None, 4, 240),
    ],
)
def test_interval_by_presence_times_backoff(
    policy: AdmissionPolicy, state: HumanState | None, backoff: int, interval_min: int
):
    early = decide(
        policy, human=state, backoff=backoff, last_tick_ts=NOW - (interval_min - 1) * MIN
    )
    due = decide(policy, human=state, backoff=backoff, last_tick_ts=NOW - (interval_min + 1) * MIN)
    assert (early.admit, early.reason) == (False, "interval")
    assert early.next_check_s == pytest.approx(1 * MIN)
    assert due.admit
    assert due.next_check_s == interval_min * MIN


@pytest.mark.parametrize(("minutes_ago", "interval_min"), [(30, 20), (90, 60)])
def test_camera_off_presence_follows_the_last_user_turn(
    policy: AdmissionPolicy, minutes_ago: int, interval_min: int
):
    admission = decide(policy, last_user_turn_ts=NOW - minutes_ago * MIN)
    assert admission.admit
    assert admission.next_check_s == interval_min * MIN


def test_human_state_outranks_the_last_user_turn(policy: AdmissionPolicy):
    admission = decide(policy, human=human(False), last_user_turn_ts=NOW - 10 * MIN)
    assert admission.next_check_s == 60 * MIN


def test_spent_budget_rejects_until_midnight(policy: AdmissionPolicy):
    admission = decide(policy, budget_ok=False)
    assert (admission.admit, admission.reason) == (False, "daily budget spent")
    assert admission.next_check_s == 10 * 3600


def test_custom_window_comes_from_config(heartbeat_config: HeartbeatConfig):
    admission = AdmissionPolicy(heartbeat_config).decide(
        NOW, datetime(2026, 11, 6, 23, 30), None, None, None, True, None, 1, False
    )
    assert admission.admit
