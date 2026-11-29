from concurrent.futures import Future

import numpy as np

from jarvis.audio.dictation import STABLE_PARTIALS, Dictation
from jarvis.contracts import FinalTranscript, Word

RATE = 16000


class FakeTranscriber:
    """Records the streams begun, the audio fed and the final passes asked for."""

    timed_s = 20.0
    fed_total = 0

    def __init__(self, tail: str = "and the rest."):
        self.begun: list[float] = []
        self.fed: list[int] = []
        self.finals: list[tuple[float, int]] = []
        self.abandoned = 0
        self.tail = tail

    def begin(self, utterance_id: str, start_ts: float):
        """Records a stream start."""
        self.begun.append(start_ts)

    def feed(self, audio: np.ndarray):
        """Records the samples fed."""
        self.fed.append(len(audio))

    def final(self, audio: np.ndarray, start_ts: float) -> Future[FinalTranscript]:
        """Returns a done future whose words read `tail`."""
        self.finals.append((start_ts, len(audio)))
        words = [
            Word(text=text, start_ts=start_ts + i, end_ts=start_ts + i + 0.5)
            for i, text in enumerate(self.tail.split())
        ]
        future: Future[FinalTranscript] = Future()
        future.set_result(
            FinalTranscript(
                ts=0.0,
                utterance_id="D-1",
                text=self.tail,
                raw_text=self.tail,
                words=words,
                tokens=[],
                corrections=[],
                t_start=start_ts,
                t_end=start_ts + len(audio) / RATE,
                mean_confidence=1.0,
            )
        )
        return future

    def abandon(self):
        """Counts the abandon."""
        self.abandoned += 1


def words(text: str, start: float = 100.0) -> list[Word]:
    return [
        Word(text=word, start_ts=start + i * 0.5, end_ts=start + i * 0.5 + 0.4)
        for i, word in enumerate(text.split())
    ]


def recording(seconds: float = 6.0) -> tuple[Dictation, FakeTranscriber]:
    transcriber = FakeTranscriber()
    dictation = Dictation(transcriber, lambda ws: " ".join(w.text for w in ws))
    dictation.feed(np.zeros(round(seconds * RATE), dtype=np.float32), 100.0)
    return dictation, transcriber


def test_a_sentence_that_holds_for_the_stable_partials_commits_and_cuts_the_audio():
    dictation, transcriber = recording()
    for _ in range(STABLE_PARTIALS):
        dictation.partial(words("Order the bearings. Then"))
    assert dictation.committed == "Order the bearings."
    cut = words("Order the bearings. Then")[2].end_ts
    assert transcriber.begun == [100.0, cut]
    assert transcriber.fed[-1] == round((106.0 - cut) * RATE)


def test_one_partial_alone_commits_nothing():
    dictation, transcriber = recording()
    dictation.partial(words("Order the bearings. Then"))
    assert dictation.committed == ""
    assert transcriber.begun == [100.0]


def test_a_sentence_that_changes_starts_counting_again():
    dictation, _ = recording()
    dictation.partial(words("Order the bearing. Then"))
    dictation.partial(words("Order the bearings. Then"))
    assert dictation.committed == ""
    dictation.partial(words("Order the bearings. Then we"))
    assert dictation.committed == "Order the bearings."


def test_a_mark_with_no_word_after_it_commits_nothing():
    dictation, _ = recording()
    for _ in range(3):
        dictation.partial(words("Order the bearings."))
    assert dictation.committed == ""


def test_a_comma_never_commits():
    dictation, _ = recording()
    for _ in range(3):
        dictation.partial(words("Dear Anna, thank you"))
    assert dictation.committed == ""


def test_questions_and_exclamations_commit():
    dictation, _ = recording()
    for _ in range(STABLE_PARTIALS):
        dictation.partial(words("Can you check? Yes!"))
    assert dictation.committed == "Can you check?"
    for _ in range(STABLE_PARTIALS):
        dictation.partial(words("Yes! Good", start=101.5))
    assert dictation.committed == "Can you check? Yes!"


def test_a_late_partial_from_the_stream_before_is_ignored():
    dictation, _ = recording()
    for _ in range(STABLE_PARTIALS):
        dictation.partial(words("One. Two"))
    for _ in range(STABLE_PARTIALS):
        dictation.partial(words("One. Two. Three"))
    assert dictation.committed == "One."


def test_finish_joins_the_committed_text_and_the_tail_pass():
    dictation, transcriber = recording()
    for _ in range(STABLE_PARTIALS):
        dictation.partial(words("Order the bearings. Then"))

    import asyncio

    text = asyncio.run(dictation.finish())

    assert text == "Order the bearings. and the rest."
    assert transcriber.finals[0][0] == words("Order the bearings. Then")[2].end_ts
    assert transcriber.abandoned == 1


def test_a_recording_with_no_audio_finishes_empty():
    import asyncio

    transcriber = FakeTranscriber()
    dictation = Dictation(transcriber, lambda ws: " ".join(w.text for w in ws))

    assert asyncio.run(dictation.finish()) == ""
    assert transcriber.finals == []


def silence_block(seconds: float) -> np.ndarray:
    return np.zeros(round(seconds * RATE), dtype=np.float32)


def test_a_pause_past_the_timed_span_still_commits_the_next_sentences():
    import asyncio

    transcriber = FakeTranscriber(tail="after the pause.")
    dictation = Dictation(transcriber, lambda ws: " ".join(w.text for w in ws))
    dictation.feed(silence_block(1.0), 100.0)
    for i in range(25):
        dictation.feed(silence_block(1.0), 101.0 + i)
    assert transcriber.finals
    assert transcriber.begun[-1] > 100.0
    start = transcriber.begun[-1]
    for _ in range(STABLE_PARTIALS):
        dictation.partial(words("Back again. Then", start=start + 0.5))
    assert dictation.committed == "Back again."
    text = asyncio.run(dictation.finish())
    assert text.startswith("after the pause.")
    assert text.endswith("Back again. after the pause.")


def test_the_held_audio_stays_bounded_across_a_long_silent_recording():
    transcriber = FakeTranscriber()
    dictation = Dictation(transcriber, lambda ws: " ".join(w.text for w in ws))
    peak = 0
    for i in range(600):
        dictation.feed(silence_block(1.0), 100.0 + i)
        peak = max(peak, dictation._samples)
    assert peak <= round((transcriber.timed_s + 1.0) * RATE)


def test_a_forced_cut_lands_at_the_quietest_stretch():
    transcriber = FakeTranscriber()
    dictation = Dictation(transcriber, lambda ws: " ".join(w.text for w in ws))
    noise = np.full(RATE, 0.3, dtype=np.float32)
    for i in range(17):
        dictation.feed(noise, 100.0 + i)
    quiet = noise.copy()
    quiet[6400:9600] = 0.0
    dictation.feed(quiet, 117.0)
    dictation.feed(noise, 118.0)
    dictation.feed(noise, 119.0)
    assert transcriber.begun[-1] == 117.0 + 8000 / RATE
