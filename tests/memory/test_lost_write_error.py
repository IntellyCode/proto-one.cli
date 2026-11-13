from jarvis.memory.lost_write_error import LostWriteError


def test_the_message_names_the_table_and_the_ids():
    error = LostWriteError("speaker_corrections", ["S-1", "S-2"])
    assert error.table == "speaker_corrections"
    assert error.ids == ["S-1", "S-2"]
    assert "speaker_corrections" in str(error)
    assert "S-1, S-2" in str(error)
