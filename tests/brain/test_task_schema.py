from jarvis.brain.task_schema import START_TASK_SCHEMA


def test_the_start_schema_requires_said_question_done_when_effort_and_model():
    assert START_TASK_SCHEMA["required"] == [
        "said",
        "question",
        "done_when",
        "effort",
        "model",
    ]
