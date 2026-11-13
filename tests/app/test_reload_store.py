import stat
from pathlib import Path

from jarvis.app.reload_state import ReloadState
from jarvis.app.reload_store import ReloadStore
from jarvis.contracts import HandoverState, PeopleState, Person, TaskRequest, TrackState

GUEST = Person(person_id="PN-G", name=None, guest_number=2, created_ts=1.0, last_spoken_ts=None)


def state(saved_ts: float = 100.0) -> ReloadState:
    return ReloadState(
        saved_ts=saved_ts,
        conversation_id="C-1",
        started_ts=10.0,
        last_ts=90.0,
        mind=HandoverState(summary="earlier", lines=["[Person] hi"], pending=["catch up"]),
        reflection=HandoverState(summary=None, lines=["[Said aloud] hello"], pending=[]),
        muted=True,
        people=PeopleState(
            tracks=[TrackState(vector=[0.6, 0.8], seconds=3.5)],
            current=0,
            guests={0: GUEST},
            present=[GUEST],
        ),
        tasks=[
            TaskRequest(
                task_id="K-1",
                conversation_id="C-1",
                origin_turn_id="T-1",
                question="What is ambiguity aversion?",
                kind="answer",
                effort="low",
                created_ts=50.0,
                started_by="quick",
            )
        ],
        cores={"K-1": 1},
        typed=True,
    )


def test_a_saved_state_comes_back_whole_and_the_file_is_removed(tmp_path: Path):
    store = ReloadStore(tmp_path / "run" / "reload.json")
    store.save(state())
    assert store.take(110.0, 600.0) == state()
    assert not (tmp_path / "run" / "reload.json").exists()
    assert store.take(110.0, 600.0) is None


def test_a_state_older_than_the_window_is_dropped_and_removed(tmp_path: Path):
    store = ReloadStore(tmp_path / "reload.json")
    store.save(state(saved_ts=100.0))
    assert store.take(1_000.0, 600.0) is None
    assert not (tmp_path / "reload.json").exists()


def test_an_unreadable_file_is_removed_and_takes_nothing(tmp_path: Path):
    path = tmp_path / "reload.json"
    path.write_text('{"saved_ts": 100.0, "conversation_id": "C-1"}')
    assert ReloadStore(path).take(110.0, 600.0) is None
    assert not path.exists()
    path.write_text("not json")
    assert ReloadStore(path).take(110.0, 600.0) is None
    assert not path.exists()


def test_a_start_without_a_file_takes_nothing(tmp_path: Path):
    assert ReloadStore(tmp_path / "reload.json").take(1.0, 600.0) is None


def test_the_reload_file_is_private(tmp_path: Path):
    path = tmp_path / "run" / "reload.json"
    ReloadStore(path).save(state())
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
