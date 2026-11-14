from jarvis.brain.task_schema import RELAUNCH_TASK_SCHEMA, START_TASK_SCHEMA


def test_the_start_schema_requires_said_question_done_when_effort_and_model():
    assert START_TASK_SCHEMA["required"] == [
        "said",
        "question",
        "done_when",
        "effort",
        "model",
    ]


def test_the_model_enum_is_haiku_sonnet_opus():
    assert START_TASK_SCHEMA["properties"]["model"]["enum"] == ["haiku", "sonnet", "opus"]


def test_relaunch_offers_write_folders():
    assert "writes" in RELAUNCH_TASK_SCHEMA["properties"]
    assert "writes" not in RELAUNCH_TASK_SCHEMA["required"]
