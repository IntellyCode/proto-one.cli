import pytest

from jarvis.voice.aside_validator import AsideValidator, words

VALIDATOR = AsideValidator(min_words=2, max_words=12, owner="Denis")


def test_the_shared_tokenizer_drops_digits_and_keeps_apostrophes_and_hyphens():
    assert words("It's 73 o'clock, right?") == ["it's", "o'clock", "right"]
    assert words("Don’t third-person it.") == ["don't", "third-person", "it"]
    assert words("—,.") == []


@pytest.mark.parametrize(
    "text",
    [
        "Hm, whether learning wears the effect down.",
        "Well, the learning side depends on whether ambiguity ever fades.",
        "Hm, the maxmin model's kinked utility is doing the work here.",
        "How I think, hm, well, partly.",
        "There's what I can see of it, and what I can't.",
        "I'm wondering whether the local parts change much.",
        "And with learning, it's how fast the ambiguity wears off.",
    ],
)
def test_thought_begun_aloud_on_the_subject_passes(text):
    assert VALIDATOR.valid(text, [])


@pytest.mark.parametrize(
    "text",
    [
        "Hearing him is the easy part; the greeting itself deserves a moment.",
        "Taking a careful moment with this one, since it asks how I think.",
        "Political risk, or the word itself, is what needs pinning down first.",
        "Let me take a moment with this one, since Denis is reaching for a name.",
        "Denis wants the deeper version of this.",
        "That's a good question to weigh.",
        "Opus is weighing the premium here.",
        "Claude is weighing the premium here.",
        "Let me think about how she frames it.",
        "Well, there are two sides to that.",
        "Half of it is about the learning.",
        "A dozen papers argue this differently.",
        "Zero holding is where the kink sits.",
        "I'm still working through the details.",
        "Mostly tension.",
        "Hm, partly the learning side.",
    ],
)
def test_process_reports_third_person_turn_comments_models_and_numbers_fail(text):
    assert not VALIDATOR.valid(text, [])


@pytest.mark.parametrize(
    "text",
    [
        "Too.",
        "Hm, the key lever here is tension, so I am checking how little it moves at swings.",
        "The strain grows like pi squared over four.",
        "Checking the seventy three newton tension.",
        "Checking the 73 newton tension.",
        "Strain goes as A²/L² here, I think.",
        "The ratio σ over μ is what matters.",
        "So the answer is the kink at zero.",
        "It turns out learning removes it.",
        "Yes, ambiguity alone explains it.",
        "Therefore the effect fades with learning.",
        "My notes on the kink are growing.",
        "Checking what the worker found about it.",
        "**Weighing** the kink holding.",
    ],
)
def test_results_numbers_symbols_internals_and_markup_fail(text):
    assert not VALIDATOR.valid(text, [])


def test_an_aside_repeating_an_earlier_line_fails():
    spoken = ["Right, the kink at the origin matters."]
    assert not VALIDATOR.valid("Hm, that kink at the origin again.", spoken)
    assert VALIDATOR.valid("Now, whether learning wears it down.", spoken)


@pytest.mark.parametrize(
    "text, spoken",
    [
        ("Well, the first part turns on whether a set of beliefs can be wide enough.", None),
        (
            "Kinks in the utility are where the band comes from, and that is the part that "
            "carries everything here.",
            "Kinks in the utility are where the band comes from.",
        ),
        (
            "Hm, whether the kink at the origin carries it.",
            "Hm, whether the kink at the origin carries it.",
        ),
        ("The kink holds, and seventy percent of holders sit still in that band.", None),
        ("Well, the static question turns on the kink, and on how wide beliefs are.", None),
        ("Taking a careful moment, since the kink at the origin carries the whole thing.", None),
    ],
)
def test_a_long_aside_is_cut_to_its_first_speakable_clause_and_content_stays_a_hard_reject(
    text, spoken
):
    assert VALIDATOR.speakable(text, []) == (None if spoken is None else spoken)


def test_a_request_for_more_time_passes_its_own_check():
    assert VALIDATOR.valid_request("Give me a few more seconds.")
    assert not VALIDATOR.valid_request("Let me think about this one a bit longer.")
    assert not VALIDATOR.valid_request("Denis, he needs a moment more.")
    assert not VALIDATOR.valid_request("Give me 5 more seconds.")
    assert not VALIDATOR.valid("Give me a few more seconds on this one.", [])
    assert not VALIDATOR.valid_request("Opus needs a few more seconds.")
