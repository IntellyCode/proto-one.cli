import numpy as np

from jarvis.speech.clip_bank import PHRASES, ClipBank
from tests.speech.fakes import CHUNK, FakeEngine


def rendered(phrases: list[str]) -> ClipBank:
    bank = ClipBank()
    bank.render(FakeEngine("alba", 2), phrases)
    return bank


def test_render_stores_the_full_audio_of_each_phrase():
    bank = rendered(["Hmm.", "Right, okay."])
    assert len(bank.samples("Hmm.")) == CHUNK
    assert len(bank.samples("Right, okay.")) == 2 * CHUNK
    assert bank.samples("Hmm.").dtype == np.float32


def test_pick_returns_least_recently_used_clip():
    bank = rendered(["a", "b", "c"])
    assert bank.pick([]) == "a"
    assert bank.pick(["a"]) == "b"
    assert bank.pick(["a", "b", "c", "a"]) == "b"


def test_pick_repeats_nothing_within_the_last_ten_picks():
    bank = rendered(PHRASES)
    picks: list[str] = []
    for _ in range(30):
        picks.append(bank.pick(picks))
    assert all(pick not in picks[max(0, i - 10) : i] for i, pick in enumerate(picks))
