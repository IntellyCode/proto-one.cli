import numpy as np
import pytest
from parakeet_mlx import AlignedResult, AlignedSentence, AlignedToken

from jarvis.speech import windowed_pass
from jarvis.speech.windowed_pass import WindowedPass

RATE = 16_000


def aligned(words: list[tuple[str, float, float]]) -> AlignedResult:
    """Returns a model result holding one token per `(text, start_s, end_s)` triple."""
    tokens = [
        AlignedToken(id=index, text=f" {word}", start=start, duration=end - start, confidence=1.0)
        for index, (word, start, end) in enumerate(words)
    ]
    text = " ".join(word for word, _, _ in words)
    return AlignedResult(text=text, sentences=[AlignedSentence(text=text, tokens=tokens)])


class FakeModel:
    """Model that returns the next scripted result and records each window's sample count."""

    preprocessor_config = None

    def __init__(self, script: list[list[tuple[str, float, float]]]):
        self.script = list(script)
        self.lengths: list[int] = []

    def generate(self, mel) -> list[AlignedResult]:
        """Returns the next scripted result for the window audio in `mel`."""
        self.lengths.append(len(mel))
        return [aligned(self.script.pop(0))]


@pytest.fixture(autouse=True)
def mel_passthrough(monkeypatch):
    """Hands the window audio to the fake model unchanged."""
    monkeypatch.setattr(windowed_pass, "get_logmel", lambda audio, config: audio)


def test_short_audio_takes_one_pass():
    model = FakeModel([[("hello", 0.5, 0.9), ("world", 1.0, 1.4)]])
    text, words, tokens = WindowedPass(model, RATE, 30.0, 2.0).run(
        np.zeros(10 * RATE, dtype=np.float32), 1000.0
    )
    assert model.lengths == [10 * RATE]
    assert text == "hello world"
    assert [word.text for word in words] == ["hello", "world"]
    assert [token.text for token in tokens] == [" hello", " world"]


def test_a_window_ends_at_the_longest_silence_in_its_second_half():
    model = FakeModel([[("a", 0.1, 0.3)], [("b", 0.1, 0.3)]])
    pass_ = WindowedPass(model, RATE, 10.0, 2.0)
    pass_.run(
        np.zeros(15 * RATE, dtype=np.float32),
        0.0,
        silences=[(6.0, 7.5), (8.0, 8.5)],
    )
    assert pass_.windows == [(0.0, 7.5), (7.5, 15.0)]
    assert model.lengths == [round(7.5 * RATE), round(7.5 * RATE)]


def test_without_a_silence_windows_overlap_and_the_join_keeps_each_word_once():
    model = FakeModel(
        [
            [("one", 0.0, 0.4), ("two", 1.0, 1.4), ("three", 8.0, 8.4), ("four", 9.0, 9.4)],
            [("three", 0.0, 0.4), ("four", 1.0, 1.4), ("five", 2.5, 2.9), ("six", 4.0, 4.4)],
        ]
    )
    pass_ = WindowedPass(model, RATE, 10.0, 2.0)
    text, words, tokens = pass_.run(np.zeros(18 * RATE, dtype=np.float32), 0.0)
    assert pass_.windows == [(0.0, 10.0), (8.0, 18.0)]
    assert text == "one two three four five six"
    assert [word.text for word in words] == ["one", "two", "three", "four", "five", "six"]
    assert [token.text for token in tokens] == [
        " one",
        " two",
        " three",
        " four",
        " five",
        " six",
    ]


def test_word_times_are_on_the_utterance_clock():
    model = FakeModel([[("first", 2.0, 2.4)], [("second", 3.0, 3.4)]])
    pass_ = WindowedPass(model, RATE, 10.0, 2.0)
    _, words, tokens = pass_.run(np.zeros(18 * RATE, dtype=np.float32), 1000.0)
    assert pass_.windows == [(1000.0, 1010.0), (1008.0, 1018.0)]
    assert [(word.text, word.start_ts) for word in words] == [
        ("first", 1002.0),
        ("second", 1011.0),
    ]
    assert [(token.text, token.start_ts) for token in tokens] == [
        (" first", 1002.0),
        (" second", 1011.0),
    ]


def test_empty_audio_returns_an_empty_result():
    model = FakeModel([])
    pass_ = WindowedPass(model, RATE, 10.0, 2.0)
    assert pass_.run(np.zeros(0, dtype=np.float32), 1000.0) == ("", [], [])
    assert model.lengths == []
    assert pass_.windows == []


class SilenceSensitiveModel:
    """Model that returns no token for a window whose audio ends in over 0.4 s of silence."""

    preprocessor_config = None

    def __init__(self):
        self.lengths: list[int] = []

    def generate(self, mel) -> list[AlignedResult]:
        """Returns one word for a window that closes on speech."""
        self.lengths.append(len(mel))
        audio = np.array(mel)
        if not np.any(audio[-round(0.4 * RATE) :]):
            return [AlignedResult(text="", sentences=[])]
        return [aligned([("hello", 0.1, 0.4)])]


def test_a_trailing_silence_is_trimmed_before_the_pass():
    model = SilenceSensitiveModel()
    audio = np.concatenate(
        [np.ones(RATE, dtype=np.float32), np.zeros(2 * RATE, dtype=np.float32)]
    )
    pass_ = WindowedPass(model, RATE, 30.0, 2.0)
    text, words, _ = pass_.run(audio, 1000.0, silences=[(1001.0, 1003.0)])
    assert model.lengths == [round(1.25 * RATE)]
    assert text == "hello"
    assert [word.text for word in words] == ["hello"]
