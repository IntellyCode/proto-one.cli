import pytest
from pydantic import ValidationError

from jarvis.mac.recurrence import Recurrence


def test_a_rule_defaults_to_every_unit_and_no_end():
    rule = Recurrence(frequency="weekly")
    assert rule.interval == 1
    assert rule.weekdays == []
    assert rule.count is None
    assert rule.until is None


@pytest.mark.parametrize("frequency", ["daily", "weekly", "monthly", "yearly"])
def test_every_frequency_is_taken(frequency):
    assert Recurrence(frequency=frequency).frequency == frequency


def test_an_unknown_frequency_is_refused():
    with pytest.raises(ValidationError):
        Recurrence(frequency="hourly")


def test_a_count_and_an_until_date_are_held_together():
    rule = Recurrence(frequency="daily", count=3, until="2026-12-31")
    assert rule.count == 3
    assert rule.until == "2026-12-31"
