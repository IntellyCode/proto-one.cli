import inspect

from jarvis.contracts import ResponderPort, TaskPort, ThoughtPort


def test_thought_port_takes_and_puts_back_thoughts():
    assert list(inspect.signature(ThoughtPort.take).parameters) == ["self", "conversation_id"]
    assert list(inspect.signature(ThoughtPort.put_back).parameters) == ["self", "thoughts"]


def test_anticipate_takes_the_heard_words_and_their_audio_end():
    assert list(inspect.signature(ResponderPort.anticipate).parameters) == [
        "self",
        "heard",
        "audio_end_ts",
    ]


def test_mind_takes_the_turn_and_the_end_of_the_speech():
    assert list(inspect.signature(ResponderPort.mind).parameters) == [
        "self",
        "turn",
        "speech_end_ts",
    ]


def test_task_port_messages_and_answers_a_task():
    assert list(inspect.signature(TaskPort.message).parameters) == ["self", "task_id", "text"]
    assert list(inspect.signature(TaskPort.answer).parameters) == ["self", "task_id", "answer"]


def test_task_port_has_get_release_and_relaunch():
    assert list(inspect.signature(TaskPort.get).parameters) == ["self", "task_id"]
    assert list(inspect.signature(TaskPort.release).parameters) == ["self", "task_id"]
    assert list(inspect.signature(TaskPort.relaunch).parameters) == [
        "self",
        "task_id",
        "effort",
        "model",
        "note",
        "writes",
    ]


def test_responder_port_injects_into_a_conversation_and_hears_the_room():
    assert list(inspect.signature(ResponderPort.inject).parameters) == [
        "self",
        "injection",
        "conversation_id",
    ]
    assert list(inspect.signature(ResponderPort.heard).parameters) == ["self", "text"]
