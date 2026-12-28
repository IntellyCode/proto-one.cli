import json
import stat
from pathlib import Path

from jarvis.app.reload_state import ReloadState
from jarvis.app.reload_store import MAX_AGE_S, ReloadStore
from jarvis.contracts import HandoverState


def state(saved_ts: float = 100.0) -> ReloadState:
    return ReloadState(
        saved_ts=saved_ts,
        conversation_id="C-1",
        started_ts=10.0,
        last_ts=90.0,
        mind=HandoverState(summary="earlier", lines=["[Person] hi"], pending=["catch up"]),
        muted=True,
        typed=True,
    )


def test_a_saved_state_comes_back_whole_and_the_file_is_removed(tmp_path: Path):
    store = ReloadStore(tmp_path / "run" / "reload.json")
    store.save(state())
    assert store.take(110.0) == state()
    assert not (tmp_path / "run" / "reload.json").exists()
    assert store.take(110.0) is None


def test_a_state_older_than_the_window_is_dropped_and_removed(tmp_path: Path):
    store = ReloadStore(tmp_path / "reload.json")
    store.save(state(saved_ts=100.0))
    assert store.take(100.0 + MAX_AGE_S + 1) is None
    assert not (tmp_path / "reload.json").exists()


def test_the_reload_file_is_private(tmp_path: Path):
    path = tmp_path / "run" / "reload.json"
    ReloadStore(path).save(state())
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_a_file_written_before_the_off_record_field_loads_with_the_span_closed(tmp_path: Path):
    path = tmp_path / "reload.json"
    data = state().model_dump(mode="json")
    data.pop("off_record")
    path.write_text(json.dumps(data))
    loaded = ReloadStore(path).take(110.0)
    assert loaded is not None
    assert loaded.off_record is False


def test_a_file_that_carries_the_requesters_words_still_loads(tmp_path: Path):
    path = tmp_path / "reload.json"
    data = state().model_dump(mode="json")
    data["requester_heard"] = {"runs": [], "typed": False}
    path.write_text(json.dumps(data))
    assert ReloadStore(path).take(110.0) == state()
