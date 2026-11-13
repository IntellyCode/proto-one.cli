from jarvis.brain.task_schema import START_TASK_SCHEMA


def test_the_start_schema_requires_said_question_done_when_kind_and_effort():
    assert START_TASK_SCHEMA["required"] == [
        "said",
        "question",
        "done_when",
        "kind",
        "effort",
    ]


def test_the_model_enum_is_haiku_sonnet_opus():
    assert START_TASK_SCHEMA["properties"]["model"]["enum"] == ["haiku", "sonnet", "opus"]
