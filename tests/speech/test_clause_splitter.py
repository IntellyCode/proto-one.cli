import re

from jarvis.speech.clause_splitter import ClauseSplitter

KNIGHT = (
    "Knightian uncertainty, from Frank Knight's Risk, Uncertainty and Profit in 1921, means you "
    "cannot even assign reliable probabilities."
)


def split(*deltas: str) -> list[str]:
    splitter = ClauseSplitter(min_words=6, deadline_s=10.0)
    clauses = [clause for delta in deltas for clause in splitter.feed(delta, 0.0)]
    return clauses + splitter.flush()


def streamed(text: str) -> list[str]:
    return re.findall(r"\s*\S+", text)


def test_closes_at_sentence_punctuation():
    assert split("Hello there. How are", " you? Fine; thanks: ok!") == [
        "Hello there.",
        "How are you?",
        "Fine;",
        "thanks:",
        "ok!",
    ]


def test_first_clause_closes_at_comma_once_it_has_six_words():
    assert split("Well, I think so, and one two three, four five") == [
        "Well, I think so, and one two three,",
        "four five",
    ]


def test_title_in_first_sentence_stays_whole():
    assert split(*streamed(KNIGHT)) == [
        "Knightian uncertainty, from Frank Knight's Risk, Uncertainty and Profit in 1921,",
        "means you cannot even assign reliable probabilities.",
    ]


def test_title_in_later_sentence_stays_whole():
    assert split(*streamed("That is the classic case. " + KNIGHT)) == [
        "That is the classic case.",
        KNIGHT,
    ]


def test_capitalised_names_stay_whole():
    assert split("I sent the draft to the referees Smith, Jones and Brown today.") == [
        "I sent the draft to the referees Smith, Jones and Brown today."
    ]


def test_pronoun_i_after_a_comma_counts_as_lowercase():
    assert split("When the data came back on Tuesday, I checked it again.") == [
        "When the data came back on Tuesday,",
        "I checked it again.",
    ]


def test_later_clauses_keep_their_commas():
    assert split("Fine. The answer may already have reached you, so I will check it.") == [
        "Fine.",
        "The answer may already have reached you, so I will check it.",
    ]


def test_comma_decision_waits_for_the_next_word():
    splitter = ClauseSplitter(min_words=6, deadline_s=10.0)
    assert splitter.feed("I will look these up and send them,", 0.0) == []
    assert splitter.feed(" tom", 0.0) == []
    assert splitter.feed("orrow ", 0.0) == ["I will look these up and send them,"]
    assert splitter.flush() == ["tomorrow"]


def test_removes_humour_tags():
    assert split("That costs ⟨h:deadpan_", "number⟩ exactly 4.2 billion.") == [
        "That costs exactly 4.2 billion."
    ]


def test_keeps_decimals_and_abbreviations_intact():
    assert split("It grew 3.", "2 percent, e.g. in May. Done") == [
        "It grew 3.2 percent, e.g. in May.",
        "Done",
    ]


def test_strips_markdown():
    text = (
        "## Plan\n"
        "**Bold** and `code` [link](http://x.io).\n"
        "- first item\n"
        "2. second item\n"
        "```python\n"
        "run()\n"
        "```\n"
    )
    assert split(text) == ["Plan", "Bold and code link.", "first item", "second item", "run()"]


def test_a_streamed_written_answer_reaches_speech_as_prose():
    text = (
        "**The short answer:** tension sets the pitch.\n\n"
        "**Why it barely moves:**\n"
        "- At small amplitude the *tension* stays put.\n"
        "* Larger swings stretch the string.\n"
        "1. First, the strain grows.\n\n"
        "---\n"
        "| Amplitude | Shift |\n"
        "|---|---|\n"
        "| small | none |\n"
    )
    assert split(*streamed(text)) == [
        "The short answer: tension sets the pitch.",
        "Why it barely moves:",
        "At small amplitude the tension stays put.",
        "Larger swings stretch the string.",
        "First, the strain grows.",
        "Amplitude Shift",
        "small none",
    ]


def test_deadline_closes_open_clause_after_last_complete_word():
    splitter = ClauseSplitter(min_words=6, deadline_s=0.5)
    assert splitter.feed("one two thr", 0.0) == []
    assert splitter.feed("ee four fi", 0.6) == ["one two three four"]
    assert splitter.flush() == ["fi"]


def test_deadline_is_silent_after_the_first_clause():
    splitter = ClauseSplitter(min_words=6, deadline_s=0.5)
    assert splitter.feed("Done. no tasks are", 0.0) == ["Done."]
    assert splitter.feed(" queued or", 0.6) == []
    assert splitter.feed(" running.", 1.2) == []
    assert splitter.flush() == ["no tasks are queued or running."]
