from jarvis.contracts import Injection
from jarvis.turns.riders import Rider, Riders

TASK = Injection(kind="session", lines=["[Session build]: finished"], source_ref="S-1")


def test_a_rider_is_taken_once_put_back_on_failure_absorbed_once_and_withdrawn():
    riders = Riders()
    events: list[str] = []
    for key in ("Q-1", "Q-2"):
        riders.offer(
            Rider(key=key, injection=TASK),
            lambda key=key: events.append(f"absorbed {key}"),
            lambda key=key: events.append(f"returned {key}"),
        )
    taken = riders.take()
    assert [rider.key for rider in taken] == ["Q-1", "Q-2"]
    assert riders.take() == []
    assert riders.taken("Q-1")
    riders.put_back(taken)
    assert riders.waiting("Q-1") and riders.waiting("Q-2")
    riders.withdraw("Q-2")
    taken = riders.take()
    riders.absorbed(taken)
    riders.absorbed(taken)
    assert events == ["returned Q-1", "returned Q-2", "absorbed Q-1"]
    assert not riders.waiting("Q-1") and not riders.taken("Q-1")
