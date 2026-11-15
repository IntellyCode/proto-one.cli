from jarvis.worker_types.prompt_value import clip, quoted


def test_quoted_escapes_line_breaks_and_quotes():
    assert quoted('a "b"\nc') == '"a \\"b\\"\\nc"'


def test_clip_ends_a_long_text_with_an_ellipsis():
    assert clip("x" * 10, 5) == "xxxx…"
