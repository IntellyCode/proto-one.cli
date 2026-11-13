from pathlib import Path

import pytest
from pydantic import ValidationError

from jarvis.workers.step_in import StepIn


def data() -> dict[str, object]:
    """Returns the fields of a step-in with string paths."""
    return {
        "task_id": "K-1",
        "session_id": "S-1",
        "cwd": "/tmp/folder",
        "settings": "/tmp/settings.json",
        "core": "worker",
        "tools": ["Read", "Grep"],
        "allowed": ["Read"],
        "add_dirs": ["/tmp/writes"],
        "trusted": True,
        "mode": "auto",
    }


def test_a_step_in_reads_paths_from_strings():
    step = StepIn.model_validate(data())
    assert isinstance(step.cwd, Path)
    assert isinstance(step.settings, Path)
    assert isinstance(step.add_dirs[0], Path)
    assert step.cwd == Path("/tmp/folder")
    assert step.settings == Path("/tmp/settings.json")
    assert step.add_dirs == [Path("/tmp/writes")]


def test_a_step_in_round_trips_through_json():
    step = StepIn.model_validate(data())
    assert StepIn.model_validate_json(step.model_dump_json()) == step


def test_a_step_in_requires_its_mode():
    values = data()
    del values["mode"]
    with pytest.raises(ValidationError):
        StepIn.model_validate(values)
