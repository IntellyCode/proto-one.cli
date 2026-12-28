import pytest

from jarvis.signals.reply_reader import ReplyReader


@pytest.fixture
def reader() -> ReplyReader:
    return ReplyReader()


def test_nothing_alone_stays_unsaid(reader):
    assert reader.read(" <|nothing|>\n") == ""


def test_a_reply_holding_the_nothing_token_anywhere_stays_unsaid(reader):
    reply = (
        'Alex is saying "Jeremy? You there? Really good." He\'s addressing someone named '
        "Jeremy, not me, so this isn't meant for Jarvis. <|nothing|>."
    )
    assert reader.read(reply) == ""


def test_a_plain_reply_gains_a_full_stop(reader):
    assert reader.read("It was Landau") == "It was Landau."


def test_a_humour_tag_leaves_before_the_closing_full_stop(reader):
    assert reader.read("It was Landau ⟨h: understatement⟩") == "It was Landau."


def test_markdown_leaves_and_a_link_keeps_its_words(reader):
    reply = reader.read("## **Landau** wrote `Mechanics`, see [the book](https://x.org)")
    assert reply == "Landau wrote Mechanics, see the book."


def test_a_lone_star_stays_and_paired_emphasis_leaves(reader):
    cases = [
        ("2*3 is six", "2*3 is six."),
        ("2*3 and 4*5 make 26", "2*3 and 4*5 make 26."),
        ("2 * 3 = 6", "2 * 3 = 6."),
        ("x*y", "x*y."),
        ("a **bold** word", "a bold word."),
        ("*italic*.", "italic."),
        ("***both***", "both."),
        ("* **Bold** item", "Bold item."),
        ("see **[the paper](u)** now", "see the paper now."),
        ("**a** and **b**", "a and b."),
    ]
    for case in cases:
        assert reader.read(case[0]) == case[1], case


def test_a_quote_inside_a_sentence_stays_with_the_full_stop_it_holds(reader):
    assert reader.read('I signed it "best, Alex."') == 'I signed it "best, Alex."'


def test_a_sentence_wrapped_in_one_quote_pair_loses_that_pair(reader):
    assert reader.read("'Hello.'") == "Hello."


def test_an_apostrophe_stays(reader):
    assert reader.read("the Joneses'") == "the Joneses'."
