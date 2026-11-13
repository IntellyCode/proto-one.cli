from jarvis.turns.word_cut import WORD_POLL_S, WORD_POLLS, WordCut
from tests.turns.fakes import FakeSpeechOutput, VirtualClock


async def test_point_names_the_clause_and_the_words_to_the_next_boundary():
    time = VirtualClock()
    speech_out = FakeSpeechOutput(time)
    speech_out.progress = [("we meet at seven", 0.30)]
    word = WordCut(speech_out, time.sleep)
    assert word.point() == ("we meet at seven", "we meet")


async def test_wait_returns_at_the_boundary():
    sleeps: list[float] = []

    async def sleep(seconds: float):
        sleeps.append(seconds)

    time = VirtualClock()
    speech_out = FakeSpeechOutput(time)
    speech_out.progress = [
        ("we meet at seven", 0.10),
        ("we meet at seven", 0.20),
        ("we meet at seven", 0.26),
    ]
    word = WordCut(speech_out, sleep)
    word.point()
    await word.wait()
    assert sleeps == [WORD_POLL_S]
    assert speech_out.progress == []


async def test_wait_returns_when_the_clause_changes():
    sleeps: list[float] = []

    async def sleep(seconds: float):
        sleeps.append(seconds)

    time = VirtualClock()
    speech_out = FakeSpeechOutput(time)
    speech_out.progress = [("we meet at seven", 0.10), ("the plan is set", 0.0)]
    word = WordCut(speech_out, sleep)
    word.point()
    await word.wait()
    assert sleeps == []


async def test_wait_ends_after_word_polls_when_progress_stalls():
    sleeps: list[float] = []

    async def sleep(seconds: float):
        sleeps.append(seconds)

    time = VirtualClock()
    speech_out = FakeSpeechOutput(time)
    speech_out.progress = [("we meet at seven", 0.10)]
    word = WordCut(speech_out, sleep)
    word.point()
    await word.wait()
    assert sleeps == [WORD_POLL_S] * WORD_POLLS


async def test_point_between_clauses_is_none_and_wait_returns_at_once():
    sleeps: list[float] = []

    async def sleep(seconds: float):
        sleeps.append(seconds)

    time = VirtualClock()
    speech_out = FakeSpeechOutput(time)
    speech_out.progress = [None]
    word = WordCut(speech_out, sleep)
    assert word.point() is None
    await word.wait()
    assert sleeps == []
