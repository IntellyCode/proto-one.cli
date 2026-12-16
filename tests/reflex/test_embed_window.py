from jarvis.reflex.embed_window import EmbedWindow

TEXT = " ".join(f"w{number}" for number in range(10))


def test_no_window_keeps_the_whole_text():
    assert EmbedWindow(None, "tail").cut(TEXT) == TEXT


def test_a_text_within_the_window_is_unchanged():
    assert EmbedWindow(10, "tail").cut(TEXT) == TEXT


def test_the_tail_keeps_the_last_words():
    assert EmbedWindow(4, "tail").cut(TEXT) == "w6 w7 w8 w9"


def test_head_and_tail_keep_the_first_and_the_last_halves():
    assert EmbedWindow(4, "head_tail").cut(TEXT) == "w0 w1 w8 w9"


def test_head_and_tail_with_an_odd_window_keeps_the_extra_word_in_the_tail():
    assert EmbedWindow(5, "head_tail").cut(TEXT) == "w0 w1 w7 w8 w9"
