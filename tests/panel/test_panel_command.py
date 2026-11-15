import pytest
from pydantic import ValidationError

from jarvis.panel.panel_command import PanelCommand

COMMAND = PanelCommand(
    op="show",
    seq=7,
    panel="K-1",
    title="Bracket · core 2",
    kind="model",
    file="/tmp/show/K-1/part.stl",
    root="/tmp/show/K-1",
)


def test_round_trips_through_json():
    assert PanelCommand.model_validate_json(COMMAND.model_dump_json()) == COMMAND


def test_defaults_a_web_panel():
    command = PanelCommand(op="release", seq=8, panel="K-1")

    assert command.kind == "web"
    assert command.title == ""
    assert command.file == ""
    assert command.root == ""


def test_rejects_an_unknown_op():
    with pytest.raises(ValidationError):
        PanelCommand(op="paint", seq=9)


def test_a_release_command_parses():
    command = PanelCommand(op="release", seq=9, panel="K-1")
    assert PanelCommand.model_validate_json(command.model_dump_json()).op == "release"


def test_a_command_carries_a_frame():
    command = PanelCommand(op="show", seq=1, frame=[1.0, 2.0, 3.0, 4.0])

    parsed = PanelCommand.model_validate_json(command.model_dump_json())
    assert parsed.frame == [1.0, 2.0, 3.0, 4.0]
    assert PanelCommand(op="release", seq=2).frame == []
