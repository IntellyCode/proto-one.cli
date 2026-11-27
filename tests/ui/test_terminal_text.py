from jarvis.ui.status_bar import margin_for
from jarvis.ui.terminal_text import clean


def test_clean_drops_escape_sequences_and_controls_and_expands_tabs():
    assert clean("a\x1b[31mred\x1b[0m b\x07c") == "ared bc"
    assert clean("a\tb") == "a    b"
    assert clean("one\r\ntwo\rthree") == "one\ntwo\nthree"
    assert clean("\x1b]0;title\x07text\x1b[2K") == "text"


def test_margins_step_down_with_the_window():
    assert [margin_for(w) for w in (60, 119, 120, 159, 160, 240)] == [1, 1, 3, 3, 6, 6]
