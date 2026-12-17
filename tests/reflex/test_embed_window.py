from jarvis.reflex.embed_window import EmbedWindow

TEXT = " ".join(f"w{number}" for number in range(10))


def test_a_text_within_the_window_is_unchanged():
    assert EmbedWindow(10).cut(TEXT) == TEXT


def test_head_and_tail_keep_the_first_and_the_last_halves():
    assert EmbedWindow(4).cut(TEXT) == "w0 w1 w8 w9"


def test_head_and_tail_with_an_odd_window_keeps_the_extra_word_in_the_tail():
    assert EmbedWindow(5).cut(TEXT) == "w0 w1 w7 w8 w9"
