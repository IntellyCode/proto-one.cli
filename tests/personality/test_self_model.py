import pytest

from jarvis.config.lessons_config import LessonsConfig
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.personality.self_model import SelfModel
from jarvis.personality.time_sense import TimeSense
from tests.personality.samples import NOW, rule, stance

LIMITS = LessonsConfig(
    explicit_promote_days=7, max_injected=12, max_injected_tokens=700, capture_budget_usd=0.5
)


@pytest.fixture
def self_model(repository: MemoryRepository, time_sense: TimeSense) -> SelfModel:
    return SelfModel(repository, time_sense, LIMITS)


async def test_session_block_selects_style_principles_candidates_and_stances(
    self_model: SelfModel, repository: MemoryRepository
):
    principles = await repository.apply(
        [rule(f"Style rule {i}.", confidence=0.5 + i / 100) for i in range(7)]
        + [
            rule("Quote the page.", about="content"),
            rule("Short in voice.", scope_tags=("voice",)),
            rule(
                "Stop when the content is done.",
                confidence=0.4,
                times_violated=2,
                last_violated_ts=NOW,
            ),
        ],
        "lessons",
        "S-1",
    )
    candidates = await repository.apply(
        [rule(f"Candidate {i}.", stage="candidate") for i in range(4)]
        + [rule("Inferred candidate.", stage="candidate", explicit=False)]
        + [rule("An observation.", stage="observation")],
        "lessons",
        "S-2",
    )
    stances = await repository.apply(
        [stance(f"Stance {i}.", f"topic {i}") for i in range(3)], "sleep_agent", "S-3"
    )
    await repository.touch([stances[2]])
    await repository.touch([stances[0]])
    block = await self_model.for_session()
    lines = block.text.splitlines()
    assert block.ids == [
        principles[9],
        *reversed(principles[2:7]),
        *candidates[:3],
        stances[0],
        stances[2],
        stances[1],
    ]
    assert lines[0] == (
        f"- {principles[9]}: Stop when the content is done. (violated 2x, last 2026-11-06)"
    )
    assert lines[1] == f"- {principles[6]}: Style rule 6."
    assert lines[6] == f"- {candidates[0]}: Candidate 0. (provisional)"
    assert lines[9] == f"- {stances[0]}: Stance 0. (stance on topic 0, confidence 0.60)"


async def test_session_block_stops_at_twelve_items(
    self_model: SelfModel, repository: MemoryRepository
):
    await repository.apply([rule(f"Rule {i}.") for i in range(6)], "lessons", "S-1")
    await repository.apply(
        [stance(f"Stance {i}.", "topic") for i in range(10)], "sleep_agent", "S-2"
    )
    assert len((await self_model.for_session()).ids) == 12


async def test_block_stops_at_the_token_cap(self_model: SelfModel, repository: MemoryRepository):
    await repository.apply([rule("x" * 1200) for _ in range(3)], "lessons", "S-1")
    block = await self_model.for_session()
    assert len(block.ids) == 2
    assert len(block.text) <= 4 * LIMITS.max_injected_tokens


async def test_scope_block_matches_tags_and_skips_excluded_ids(
    self_model: SelfModel, repository: MemoryRepository
):
    ids = await repository.apply(
        [
            rule("Open the page before quoting it.", scope_tags=("wiki_fact",), confidence=0.9),
            rule("Keep voice replies short.", stage="candidate", scope_tags=("voice",)),
            rule("Global style rule.", scope_tags=("global",)),
            rule("Excluded rule.", scope_tags=("voice",)),
            rule("Voice observation.", stage="observation", scope_tags=("voice",)),
        ]
        + [rule(f"Wiki rule {i}.", scope_tags=("wiki_fact",), confidence=0.5) for i in range(3)],
        "lessons",
        "S-1",
    )
    block = await self_model.for_scope(["voice", "wiki_fact", "evening"], {ids[3]})
    assert block.ids == [ids[0], ids[1], ids[5], ids[6]]
    assert block.text.splitlines()[1] == f"- {ids[1]}: Keep voice replies short. (provisional)"
