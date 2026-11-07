import pytest

from jarvis.brain.bridge_validator import BridgeValidator

VALIDATOR = BridgeValidator(max_words=12, social_max_words=15)


@pytest.mark.parametrize(
    "text",
    [
        "Hm. Two questions there, really.",
        "Well, there's more than one side to that.",
        "The train times, right.",
        "Fair point about the timing there",
    ],
)
def test_accepts_floor_taking_lines(text):
    assert VALIDATOR.valid(text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Right, the folder lists 2 urns.",
        "Yes, that is a good one.",
        "No, that is a good one.",
        "Honestly, I don't know that one.",
        "Honestly, I don’t know that one.",
        "Hmm, let me check the page.",
        "I will look into that.",
        "I'll look into that one.",
        "Um, that is a good one.",
        "Right, uh, that is a good one.",
        "Right. That is good. Very good.",
        "Sure, go ahead. What do you need?",
        "Mostly the tension, and one exception.",
        "Paris, of course.",
        "It's the tension, really.",
        "Well, partly, the learning undoes it.",
        "Let me think about this one a bit longer.",
        "Hm, he wants the deeper version.",
        "Right, that is a really very good one to think through carefully now.",
    ],
)
def test_rejects_committing_or_malformed_lines(text):
    assert not VALIDATOR.valid(text)


@pytest.mark.parametrize(
    "text, valid",
    [
        ("Yes, I can hear you clearly.", True),
        ("Evening, Denis. Good to have you back.", True),
        ("Hello there, I'll be here whenever you need me.", True),
        ("Hello, the plan has 3 steps.", False),
        ("Um, hello there.", False),
        ("Hello there, he is back.", False),
        ("Hello there, and it is very good to meet you after so much work today, Denis.", False),
    ],
)
def test_a_social_reply_may_answer_but_stays_short(text, valid):
    assert VALIDATOR.valid_reply(text) is valid
