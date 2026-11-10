import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.lexicon_curator import LexiconCurator
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.memory import MemoryStore
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from tests.fakes import FakeRunSink
from tests.fakes.owner import owner
from tests.lexicon.samples import answer, correction, seed, term, voice


@pytest.mark.sdk
async def test_live_curation_proposes_jervis_for_jarvis(
    store: MemoryStore,
    bus: EventBus,
    config: JarvisConfig,
    prompts: PromptLibrary,
    ordinary: OrdinaryWords,
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await seed(
        store,
        [
            voice(
                "T-1",
                "C-live",
                100.0,
                "as Jervis, so my personal assistant",
                text="as Jarvis, so my personal assistant",
                corrections=[correction("Jervis", "L-Jarvis", "Jarvis")],
            ),
            answer("T-2", "C-live", 102.0, "Yes, I am Jarvis, your personal assistant."),
        ],
    )
    gateway = ClaudeGateway(config.claude, config.budget, FakeRunSink(), bus)
    matcher = LexiconMatcher(config.lexicon, ordinary, config.words)
    guard = AliasGuard(config.lexicon, ordinary, config.words)
    curator = LexiconCurator(store, gateway, prompts, owner(), config, matcher, guard, ordinary)
    await curator.run()
    [candidate] = await store.lexicon.aliases("owner", ["candidate"])
    assert (candidate.alias, candidate.term_id) == ("Jervis", "L-Jarvis")
    assert candidate.evidence[0]["signal"] == "claude_resolved"
