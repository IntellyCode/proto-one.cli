import inspect

from jarvis.contracts import ResponderPort, ThoughtPort


def test_thought_port_takes_and_puts_back_thoughts():
    assert list(inspect.signature(ThoughtPort.take).parameters) == ["self", "conversation_id"]
    assert list(inspect.signature(ThoughtPort.put_back).parameters) == ["self", "thoughts"]


def test_responder_port_injects_into_a_conversation_and_hears_the_room():
    assert list(inspect.signature(ResponderPort.inject).parameters) == [
        "self",
        "injection",
        "conversation_id",
    ]
    assert list(inspect.signature(ResponderPort.heard).parameters) == ["self", "text"]
