import pytest

from jarvis.config import JarvisConfig
from jarvis.lexicon.curation_query import CurationQuery
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.memory import MemoryStore
from jarvis.personality.prompt_library import PromptLibrary
from tests.fakes import FakeClaudeGateway
from tests.fakes.owner import owner
from tests.lexicon.samples import answer, decision, reply, seed, term, voice

HEARD = "as Jervis, so my personal assistant"


@pytest.fixture
def matcher(config: JarvisConfig, ordinary: OrdinaryWords) -> LexiconMatcher:
    return LexiconMatcher(config.lexicon, ordinary, config.words)


@pytest.fixture
def query(
    store: MemoryStore,
    gateway: FakeClaudeGateway,
    prompts: PromptLibrary,
    config: JarvisConfig,
    matcher: LexiconMatcher,
    tmp_path,
) -> CurationQuery:
    return CurationQuery(
        store, gateway, prompts, owner(), config, matcher, tmp_path / "run" / "lexicon"
    )


async def test_contexts_hold_an_answered_turn_with_its_answer_and_next_user_turns(
    store: MemoryStore, query: CurationQuery
):
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "Ask Zorblick."),
            answer("T-2", "C-1", 102.0, "Sure."),
            voice("T-3", "C-1", 104.0, "And Quuxen?"),
            voice("T-4", "C-1", 106.0, "Please."),
        ],
    )
    [(turn, answered, later)] = await query.contexts()
    assert (turn.turn_id, answered.turn_id) == ("T-1", "T-2")
    assert [other.turn_id for other in later] == ["T-3", "T-4"]


async def test_contexts_leave_out_a_turn_without_an_answer(
    store: MemoryStore, query: CurationQuery
):
    await seed(store, [voice("T-1", "C-1", 100.0, "Ask Zorblick.")])
    assert await query.contexts() == []


async def test_contexts_drop_the_turns_recorded_at_the_watermark(
    store: MemoryStore, query: CurationQuery
):
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "Ask Zorblick."),
            answer("T-2", "C-1", 102.0, "Sure."),
            voice("T-3", "C-2", 200.0, "Ask Quuxen."),
            answer("T-4", "C-2", 202.0, "Yes."),
        ],
    )
    await store.kv.set("lexicon.through_ts", "100.0")
    await store.kv.set("lexicon.through_ids", '["T-1"]')
    [(turn, _, _)] = await query.contexts()
    assert turn.turn_id == "T-3"


async def test_watermark_returns_the_latest_start_and_the_ids_there(query: CurationQuery):
    contexts = [
        (
            voice("T-1", "C-1", 100.0, "one"),
            answer("T-2", "C-1", 102.0, "two"),
            [],
        ),
        (
            voice("T-3", "C-2", 200.0, "three"),
            answer("T-4", "C-2", 202.0, "four"),
            [],
        ),
        (
            voice("T-5", "C-3", 200.0, "five"),
            answer("T-6", "C-3", 202.0, "six"),
            [],
        ),
    ]
    assert query.watermark(contexts) == (200.0, ["T-3", "T-5"])


async def test_a_pass_at_the_stored_watermark_keeps_the_stored_ids(
    store: MemoryStore, query: CurationQuery
):
    await seed(
        store,
        [
            voice("T-3", "C-2", 100.0, "Ask Quuxen."),
            answer("T-4", "C-2", 102.0, "Yes."),
        ],
    )
    await store.kv.set("lexicon.through_ts", "100.0")
    await store.kv.set("lexicon.through_ids", '["T-1"]')
    contexts = await query.contexts()
    assert query.watermark(contexts) == (100.0, ["T-1", "T-3"])


async def test_ask_sends_the_prompt_and_reads_the_decisions(
    store: MemoryStore, gateway: FakeClaudeGateway, query: CurationQuery
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, HEARD),
            answer("T-2", "C-1", 102.0, "I am Jarvis."),
        ],
    )
    contexts = await query.contexts()
    gateway.script("sleep_light", reply([decision("T-1", "Jervis", "Jarvis", "claude_resolved")]))
    decisions = await query.ask(contexts, "R-1")
    assert [judged.raw_span for judged in decisions] == ["Jervis"]
    [prompt] = gateway.sessions[0].prompts
    assert "[Context]: canonical terms: Jarvis" in prompt
    assert f"[Person: Denis]: {HEARD}\n" in prompt


async def test_ask_names_an_unknown_person_as_a_guest(
    store: MemoryStore, gateway: FakeClaudeGateway, query: CurationQuery
):
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "Ask Zorblick.", person_id="PN-GONE"),
            answer("T-2", "C-1", 102.0, "Sure."),
        ],
    )
    contexts = await query.contexts()
    gateway.script("sleep_light", reply([]))
    await query.ask(contexts, "R-1")
    [prompt] = gateway.sessions[0].prompts
    assert "[Guest]: Ask Zorblick.\n" in prompt


async def test_contexts_read_kept_turns(store: MemoryStore, query: CurationQuery):
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "Ask Zorblick."),
            answer("T-2", "C-1", 102.0, "Sure."),
            voice("T-3", "C-1", 104.0, "And Quuxen?", off_record=True),
            answer("T-4", "C-1", 106.0, "As you like."),
            voice("T-5", "C-1", 108.0, "Please."),
        ],
    )
    [(turn, answered, later)] = await query.contexts()
    assert (turn.turn_id, answered.turn_id) == ("T-1", "T-2")
    assert [other.turn_id for other in later] == ["T-5"]
