import json
import random

import pytest

from jarvis.brain.speak_stream import SpeakStream

TEXTS = [
    "Plain words, nothing more.",
    'She said "wait" and left.\nThen a new line\tand a tab.',
    "Back\\slash and a / slash.",
    "Café — naïve “quotes”.",
    "Emoji \U0001f600 here.",
    "",
]


def stream_of(text: str, cuts: list[int]) -> tuple[str, dict]:
    """Returns the SpeakStream's decoded text of `{"text": text}` fed in fragments cut at `cuts`."""
    raw = json.dumps({"text": text})
    points = [0, *sorted(set(cuts)), len(raw)]
    stream = SpeakStream()
    decoded = "".join(stream.feed(raw[a:b]) for a, b in zip(points, points[1:], strict=False))
    rest, whole = stream.finish({"text": text})
    assert whole == text
    return decoded + rest, {"text": text}


@pytest.mark.parametrize("text", TEXTS)
def test_the_decoded_text_equals_the_json_text_in_one_fragment(text):
    assert stream_of(text, [])[0] == text.rstrip()


@pytest.mark.parametrize("text", TEXTS)
def test_the_decoded_text_equals_the_json_text_in_every_two_way_split(text):
    raw = json.dumps({"text": text})
    for cut in range(len(raw) + 1):
        assert stream_of(text, [cut])[0] == text.rstrip()


@pytest.mark.parametrize("text", TEXTS)
def test_the_decoded_text_equals_the_json_text_one_character_at_a_time(text):
    raw = json.dumps({"text": text})
    assert stream_of(text, list(range(1, len(raw))))[0] == text.rstrip()


def test_random_splits_inside_escapes_and_unicode_sequences_decode_the_whole_text():
    rng = random.Random(7)
    text = 'Line\n"quoted" café \U0001f600 — back\\slash.'
    raw = json.dumps({"text": text})
    for _ in range(200):
        cuts = rng.sample(range(1, len(raw)), rng.randint(1, 12))
        assert stream_of(text, cuts)[0] == text


def test_the_decoded_text_matches_json_loads_for_the_whole_input():
    text = 'Mixed é "q" \n \U0001f600'
    raw = json.dumps({"text": text})
    assert json.loads(raw)["text"] == text
    assert stream_of(text, [5, 13, len(raw) - 4])[0] == text


def test_trailing_whitespace_waits_for_a_later_character():
    stream = SpeakStream()
    assert stream.feed('{"text": "One. ') == "One."
    assert stream.feed("Two  ") == " Two"
    assert stream.feed("\\n") == ""
    assert stream.feed('end"}') == "  \nend"


def test_the_remainder_of_a_call_is_what_the_fragments_left():
    stream = SpeakStream()
    assert stream.feed('{"text": "One. Two') == "One. Two"
    assert stream.finish({"text": "One. Two. Three."}) == (". Three.", "One. Two. Three.")


def test_a_call_without_text_decodes_nothing():
    stream = SpeakStream()
    assert stream.feed('{"repeat": "S3"}') == ""
    assert stream.finish({"repeat": "S3"}) == ("", "")


def test_a_key_split_across_fragments_is_found():
    stream = SpeakStream()
    assert [stream.feed(part) for part in ['{"te', 'xt":', ' "Hi', '"}']] == ["", "", "Hi", ""]
