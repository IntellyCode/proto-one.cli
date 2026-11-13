from jarvis.memory.kept_turns import kept_turns


def test_kept_turns_names_its_alias():
    condition = kept_turns("t")
    assert "t.off_record = 0" in condition
    assert "t.turn_id NOT IN" in condition
