from jarvis.contracts import (
    Event,
    HumanState,
    PartialTranscript,
    VadFrame,
    WorkerStream,
)


def test_lossy_marks_exactly_the_telemetry():
    import jarvis.contracts.events as events

    classes = {
        value
        for value in vars(events).values()
        if isinstance(value, type) and issubclass(value, Event)
    }
    assert {cls for cls in classes if cls.lossy} == {
        VadFrame,
        PartialTranscript,
        HumanState,
        WorkerStream,
    }
    assert "lossy" not in VadFrame.model_fields
