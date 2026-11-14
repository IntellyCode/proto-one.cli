from collections import deque
from pathlib import Path

from jarvis.heartbeat.curiosity import Curiosity
from jarvis.heartbeat.read_start import ReadStart
from jarvis.heartbeat.steer import Steer


class StandingSteers:
    """`Steers` stand-in that serves the given steers and records its recorded reads."""

    def __init__(self, *steers: Steer):
        self._steers = list(steers)
        self.recorded: list[tuple[str, Path, object]] = []

    async def standing(self) -> list[Steer]:
        """Returns the given steers."""
        return self._steers

    async def record(self, intention_id: str, page: Path, outcome: object) -> None:
        """Records the read on its steer."""
        self.recorded.append((intention_id, page, outcome))


class Picks:
    """`SteerPicker` stand-in that serves the given answers in order per steer."""

    def __init__(self, answers: dict[str, list[str | None]] | None = None):
        self._answers = {key: deque(values) for key, values in (answers or {}).items()}
        self.calls: list[tuple[str, set[str]]] = []

    async def next_page(self, steer: Steer, exclude: set[str]) -> Path | None:
        """Returns the steer's next queued answer, recording the call."""
        self.calls.append((steer.intention_id, set(exclude)))
        answers = self._answers.get(steer.intention_id)
        answer = answers.popleft() if answers else None
        return None if answer is None else Path(answer)


class Endless:
    """`SteerPicker` stand-in that answers a new steered page on every call."""

    def __init__(self):
        self.calls = 0

    async def next_page(self, steer: Steer, exclude: set[str]) -> Path | None:
        """Returns a fresh page for every steer."""
        self.calls += 1
        return Path(f"steered/{self.calls}.md")


def make_steer(intention_id: str, subject: str, weight: float) -> Steer:
    """Returns a steer with `intention_id`, `subject` and `weight` and no reads."""
    return Steer(
        intention_id=intention_id,
        subject=subject,
        created_ts=0.0,
        weight=weight,
        reads=[],
        total_reads=0,
        on_idea_reads=0,
    )


def build(
    steers: StandingSteers | None = None,
    picks: Picks | Endless | None = None,
    paused: bool = False,
    steer_share: float = 0.0,
    seed: int = 0,
) -> Curiosity:
    """Returns a `Curiosity` over the stand-ins."""
    return Curiosity(
        steers if steers is not None else StandingSteers(),
        picks if picks is not None else Picks(),
        lambda: paused,
        steer_share,
        seed,
    )


async def test_a_paused_switch_returns_no_starts():
    picks = Picks({"I-1": ["papers/a.md"]})
    curiosity = build(
        StandingSteers(make_steer("I-1", "urn models", 1.0)), picks, paused=True, steer_share=1.0
    )
    assert await curiosity.next_reads(1) == []
    assert picks.calls == []


async def test_with_no_steer_every_start_is_empty():
    curiosity = build()
    assert await curiosity.next_reads(3) == [ReadStart(page=None, steer=None)] * 3


async def test_a_full_share_and_a_fresh_steer_start_at_its_page():
    steer = make_steer("I-1", "urn models", 1.0)
    picks = Picks({"I-1": ["papers/a.md", "papers/b.md"]})
    curiosity = build(StandingSteers(steer), picks, steer_share=1.0)
    starts = await curiosity.next_reads(2)
    assert [start.page for start in starts] == [Path("papers/a.md"), Path("papers/b.md")]
    assert [start.steer for start in starts] == [steer, steer]
    assert picks.calls == [("I-1", set()), ("I-1", {"papers/a.md"})]


async def test_a_steer_without_a_page_starts_empty():
    picks = Picks({"I-1": [None]})
    curiosity = build(
        StandingSteers(make_steer("I-1", "urn models", 1.0)), picks, steer_share=1.0
    )
    assert await curiosity.next_reads(1) == [ReadStart(page=None, steer=None)]
    assert picks.calls == [("I-1", set())]


async def test_a_zero_steer_share_asks_no_steer():
    picks = Picks({"I-1": ["papers/a.md"]})
    curiosity = build(
        StandingSteers(make_steer("I-1", "urn models", 1.0)), picks, steer_share=0.0
    )
    assert await curiosity.next_reads(1) == [ReadStart(page=None, steer=None)]
    assert picks.calls == []


async def test_the_steered_share_follows_the_summed_weight():
    curiosity = build(
        StandingSteers(make_steer("I-1", "urn models", 0.25)),
        Endless(),
        steer_share=1.0,
    )
    steered = 0
    for _ in range(400):
        [start] = await curiosity.next_reads(1)
        if start.steer is not None:
            steered += 1
    assert 70 <= steered <= 130


async def test_steers_are_drawn_in_proportion_to_their_weight():
    steers = StandingSteers(
        make_steer("I-1", "urn models", 1.0), make_steer("I-2", "political risk", 0.25)
    )
    curiosity = build(steers, Endless(), steer_share=1.0)
    first = 0
    for _ in range(500):
        [start] = await curiosity.next_reads(1)
        if start.steer is not None and start.steer.intention_id == "I-1":
            first += 1
    assert 330 <= first <= 470


async def test_remember_records_the_read_page_on_the_steer():
    steers = StandingSteers(make_steer("I-1", "urn models", 1.0))
    curiosity = build(steers, Picks({"I-1": ["papers/a.md"]}), steer_share=1.0)
    [start] = await curiosity.next_reads(1)
    outcome = object()
    await curiosity.remember(start, Path("other.md"), outcome)
    assert steers.recorded == [("I-1", Path("other.md"), outcome)]


async def test_remember_of_an_undirected_read_records_nothing():
    steers = StandingSteers(make_steer("I-1", "urn models", 1.0))
    curiosity = build(steers, Picks({"I-1": [None]}), steer_share=1.0)
    [start] = await curiosity.next_reads(1)
    await curiosity.remember(start, Path("notes/a.md"), object())
    assert steers.recorded == []
