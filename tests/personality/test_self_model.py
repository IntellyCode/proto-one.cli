import pytest

from jarvis.memory.memory_repository import MemoryRepository
from jarvis.personality.self_model import SelfModel
from jarvis.personality.time_sense import TimeSense
from tests.personality.samples import NOW, rule


@pytest.fixture
def self_model(repository: MemoryRepository, time_sense: TimeSense) -> SelfModel:
    return SelfModel(repository, time_sense)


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


async def test_a_rule_line_carries_its_violations(
    self_model: SelfModel, repository: MemoryRepository
):
    [rule_id] = await repository.apply(
        [rule("Stop when the content is done.", times_violated=2, last_violated_ts=NOW)],
        "lessons",
        "S-1",
    )
    [memory] = await repository.get([rule_id])
    assert self_model.line(memory) == (
        f"{rule_id}: Stop when the content is done. (violated 2x, last 2026-11-06)"
    )
