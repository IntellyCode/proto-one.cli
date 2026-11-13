from jarvis.memory.migration_error import MigrationError


def test_the_message_names_the_expected_and_found_counts():
    error = MigrationError("memories", 7, 8)
    assert error.table == "memories"
    assert error.expected == 7
    assert error.found == 8
    assert "expected 7, found 8" in str(error)
