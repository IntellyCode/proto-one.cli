import pytest
from pydantic import ValidationError

from jarvis.panel.panel_event import PanelEvent


def test_parses_a_closed_event_line():
    event = PanelEvent.model_validate_json('{"event": "closed", "seq": 4, "panel": "K-1"}')

    assert event.event == "closed"
    assert event.seq == 4
    assert event.panel == "K-1"
    assert event.displays == 0
    assert event.message == ""


def test_round_trips_through_json():
    event = PanelEvent(event="ready", seq=0, displays=2)

    assert PanelEvent.model_validate_json(event.model_dump_json()) == event


def test_rejects_an_unknown_event():
    with pytest.raises(ValidationError):
        PanelEvent.model_validate_json('{"event": "painted", "seq": 4}')


def test_a_closed_event_carries_a_frame():
    event = PanelEvent(event="closed", seq=3, frame=[1.0, 2.0, 3.0, 4.0])

    parsed = PanelEvent.model_validate_json(event.model_dump_json())
    assert parsed.frame == [1.0, 2.0, 3.0, 4.0]
    assert PanelEvent(event="closed", seq=4).frame == []
