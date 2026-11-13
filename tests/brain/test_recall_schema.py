from jarvis.brain.recall_schema import RECALL_DEEP_SCHEMA


def test_the_schema_requires_a_query():
    assert RECALL_DEEP_SCHEMA["required"] == ["query"]
    assert set(RECALL_DEEP_SCHEMA["properties"]) == {"query", "since", "until"}
