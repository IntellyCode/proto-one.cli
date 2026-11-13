import pytest
from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.contracts import Person
from jarvis.lexicon.alias_guard import AliasGuard
from jarvis.lexicon.lexicon_curator import LexiconCurator
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.memory import MemoryStore
from jarvis.personality.prompt_library import PromptLibrary
from tests.fakes import FakeClaudeGateway
from tests.fakes.owner import owner
from tests.lexicon.samples import (
    alias,
    answer,
    correction,
    decision,
    final,
    reply,
    seed,
    term,
    turn,
    voice,
)

HEARD = "as Jervis, so my personal assistant"
FIXED = "as Jarvis, so my personal assistant"


@pytest.fixture
def matcher(config: JarvisConfig, ordinary: OrdinaryWords) -> LexiconMatcher:
    return LexiconMatcher(config.lexicon, ordinary, config.words)


@pytest.fixture
def curator(
    store: MemoryStore,
    gateway: FakeClaudeGateway,
    prompts: PromptLibrary,
    config: JarvisConfig,
    matcher: LexiconMatcher,
    ordinary: OrdinaryWords,
) -> LexiconCurator:
    guard = AliasGuard(config.lexicon, ordinary, config.words)
    return LexiconCurator(store, gateway, prompts, owner(), config, matcher, guard, ordinary)


def jervis(turn_id: str, conversation_id: str, t_start: float, **fields):
    fix = correction("Jervis", "L-Jarvis", "Jarvis", fields.pop("alias_id", None))
    return voice(turn_id, conversation_id, t_start, HEARD, text=FIXED, corrections=[fix], **fields)


async def revisions(store: MemoryStore) -> list[tuple[str, str]]:
    rows = await store.database.run(
        lambda connection: connection.execute(
            "SELECT op, author FROM lexicon_revisions ORDER BY rowid"
        ).fetchall()
    )
    return [tuple(row) for row in rows]


async def test_evidence_from_two_conversations_activates_an_alias(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator, config: JarvisConfig
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await seed(
        store,
        [
            jervis("T-1", "C-1", 100.0),
            answer("T-2", "C-1", 102.0, "I am Jarvis, your assistant."),
            jervis("T-3", "C-2", 200.0),
            answer("T-4", "C-2", 202.0, "Jarvis here."),
        ],
    )
    gateway.script(
        "sleep_light",
        reply(
            [
                decision("T-1", "Jervis", "Jarvis", "claude_resolved"),
                decision("T-3", "Jervis", "Jarvis", "claude_resolved"),
            ]
        ),
    )
    await curator.run()
    [learned] = await store.lexicon.aliases("owner", ["active"])
    assert (learned.alias, learned.term_id, learned.n_conversations) == ("Jervis", "L-Jarvis", 2)
    assert [item["turn_id"] for item in learned.evidence] == ["T-1", "T-3"]
    assert await revisions(store) == [
        ("propose_alias", "curator"),
        ("support_alias", "curator"),
        ("accept_alias", "curator"),
    ]
    [opened] = gateway.opens
    assert (opened["role"], opened["effort"]) == ("sleep_light", "low")
    assert opened["max_budget_usd"] == config.lexicon.curate_budget_usd
    assert f"[Person: Denis]: {HEARD}\n" in gateway.sessions[0].prompts[0]
    assert await store.kv.get("lexicon.through_ts") == "200.0"
    [jarvis] = await store.lexicon.terms("shared", ["active"])
    assert jarvis.hits == 2


async def test_an_owner_repeat_in_one_conversation_activates_an_alias(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await seed(
        store,
        [
            jervis("T-1", "C-1", 100.0),
            answer("T-2", "C-1", 102.0, "I am Jarvis."),
            jervis("T-3", "C-1", 104.0),
            answer("T-4", "C-1", 106.0, "Still Jarvis."),
        ],
    )
    gateway.script(
        "sleep_light",
        reply(
            [
                decision("T-1", "Jervis", "Jarvis", "claude_resolved"),
                decision("T-3", "Jervis", "Jarvis", "owner_repeated"),
            ]
        ),
    )
    await curator.run()
    [active] = await store.lexicon.aliases("owner", ["active"])
    assert (active.alias, active.n_conversations) == ("Jervis", 1)
    assert [item["turn_id"] for item in active.evidence] == ["T-1", "T-3"]
    assert await revisions(store) == [
        ("propose_alias", "curator"),
        ("support_alias", "curator"),
        ("accept_alias", "curator"),
    ]


async def test_a_typed_spelling_after_a_mishearing_activates_the_alias(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "What did Jilbour write?"),
            answer("T-2", "C-1", 102.0, "Gilboa wrote on maxmin."),
            turn("T-3", "C-1", 104.0, "Gilboa", speaker="user", channel="text"),
        ],
    )
    gateway.script(
        "sleep_light",
        reply([decision("T-1", "Jilbour", "Gilboa", "claude_resolved")]),
    )
    await curator.run()
    [gilboa] = await store.lexicon.terms("shared", ["active", "known"])
    [active] = await store.lexicon.aliases("owner", ["active"])
    assert (gilboa.source, active.alias, active.term_id) == (
        "owner_typed",
        "Jilbour",
        gilboa.term_id,
    )
    assert [item["signal"] for item in active.evidence] == ["owner_corrected"]


async def test_an_explicit_correction_activates_an_alias_at_once(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "Javas, are you there?"),
            answer("T-2", "C-1", 102.0, "I am here."),
            voice("T-3", "C-1", 104.0, "I said Jarvis, not Javas."),
            answer("T-4", "C-1", 106.0, "Noted."),
        ],
    )
    gateway.script("sleep_light", reply([decision("T-1", "Javas", "Jarvis", "owner_corrected")]))
    await curator.run()
    [active] = await store.lexicon.aliases("owner", ["active"])
    assert (active.alias, active.accepted_ts is not None) == ("Javas", True)


async def test_two_undos_retire_an_alias(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await store.lexicon.upsert_alias(alias("Jervis", "L-Jarvis", "active"))
    turns = []
    for n, conversation_id in enumerate(["C-1", "C-2"]):
        start = 100.0 * (n + 1)
        turns += [
            jervis(f"T-{n}a", conversation_id, start, alias_id="AL-Jervis"),
            answer(f"T-{n}b", conversation_id, start + 2, "Jarvis here."),
            voice(f"T-{n}c", conversation_id, start + 4, "No, Jervis, my colleague."),
            answer(f"T-{n}d", conversation_id, start + 6, "Understood."),
        ]
    await seed(store, turns)
    gateway.script(
        "sleep_light",
        reply([decision("T-0a", "Jervis", None, "undo"), decision("T-1a", "Jervis", None, "undo")]),
    )
    await curator.run()
    [retired] = await store.lexicon.aliases("owner", ["retired"])
    assert (retired.alias, retired.undone, retired.retired_reason) == (
        "Jervis",
        2,
        "Jervis was meant as heard.",
    )
    assert [op for op, _ in await revisions(store)] == ["undo", "undo", "retire_alias"]


async def test_two_undos_of_a_fuzzy_correction_block_the_span(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await seed(
        store,
        [
            jervis("T-1", "C-1", 100.0),
            answer("T-2", "C-1", 102.0, "Jarvis here."),
            jervis("T-3", "C-2", 200.0),
            answer("T-4", "C-2", 202.0, "Jarvis here."),
        ],
    )
    gateway.script(
        "sleep_light",
        reply([decision("T-1", "Jervis", None, "undo"), decision("T-3", "Jervis", None, "undo")]),
    )
    await curator.run()
    [blocked] = await store.lexicon.aliases("owner", ["blocked"])
    assert (blocked.alias, blocked.term_id, blocked.undone) == ("Jervis", "L-Jarvis", 2)
    assert [op for op, _ in await revisions(store)] == ["undo", "undo", "block_alias"]


async def test_a_spelling_from_no_authoritative_source_writes_nothing(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await seed(
        store,
        [voice("T-1", "C-1", 100.0, "Ask Zorblick about it."), answer("T-2", "C-1", 102.0, "OK.")],
    )
    gateway.script(
        "sleep_light", reply([decision("T-1", "Zorblick", "Zorbleck", "claude_resolved", 0.9)])
    )
    await curator.run()
    assert await store.lexicon.aliases("owner", ["candidate", "active"]) == []
    assert await store.lexicon.terms("shared", ["known", "active"]) == [term("Jarvis")]
    assert await revisions(store) == []


async def test_a_typed_spelling_becomes_an_owner_typed_term(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await seed(
        store,
        [
            turn("T-0", "C-1", 90.0, "Tell me about Gilboa.", speaker="user", channel="text"),
            voice("T-1", "C-1", 100.0, "What did Jilbour write?"),
            answer("T-2", "C-1", 102.0, "Gilboa wrote on maxmin."),
        ],
    )
    gateway.script("sleep_light", reply([decision("T-1", "Jilbour", "Gilboa", "claude_resolved")]))
    await curator.run()
    [gilboa] = await store.lexicon.terms("shared", ["active"])
    assert (gilboa.term, gilboa.source) == ("Gilboa", "owner_typed")
    [candidate] = await store.lexicon.aliases("owner", ["candidate"])
    assert (candidate.alias, candidate.term_id) == ("Jilbour", gilboa.term_id)


async def test_a_guarded_span_writes_nothing(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await store.lexicon.upsert_term(term("Knightian"))
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "Is nation uncertainty real?"),
            answer("T-2", "C-1", 102.0, "Knightian uncertainty is real."),
            voice("T-3", "C-1", 104.0, "Tell me more about nation uncertainty."),
            answer("T-4", "C-1", 106.0, "Gladly."),
        ],
    )
    gateway.script(
        "sleep_light", reply([decision("T-1", "nation", "Knightian", "owner_corrected", 0.9)])
    )
    await curator.run()
    assert await store.lexicon.aliases("owner", ["candidate", "active"]) == []


async def test_a_refused_alias_logs_its_words_at_debug_only(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await store.lexicon.upsert_term(term("Knightian"))
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "Is nation uncertainty real?"),
            answer("T-2", "C-1", 102.0, "Knightian uncertainty is real."),
            voice("T-3", "C-1", 104.0, "Tell me more about nation uncertainty."),
            answer("T-4", "C-1", 106.0, "Gladly."),
        ],
    )
    gateway.script(
        "sleep_light", reply([decision("T-1", "nation", "Knightian", "owner_corrected", 0.9)])
    )
    records = []
    sink = logger.add(records.append, level="DEBUG")
    await curator.run()
    logger.remove(sink)
    info = [r.record["message"] for r in records if r.record["level"].name == "INFO"]
    debug = [r.record["message"] for r in records if r.record["level"].name == "DEBUG"]
    assert any("Lexicon alias for Knightian refused" in message for message in info)
    assert not any("nation" in message for message in info)
    assert any("'nation'" in message for message in debug)


async def test_a_phrase_of_ordinary_words_needs_three_conversations(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await store.lexicon.upsert_term(term("Knightian uncertainty"))
    turns = []
    for n in range(3):
        start = 100.0 * (n + 1)
        turns += [
            voice(f"T-{n}a", f"C-{n}", start, "Is nation uncertainty real?"),
            answer(f"T-{n}b", f"C-{n}", start + 2, "Knightian uncertainty is."),
            voice(f"T-{n}c", f"C-{n}", start + 4, "Nation uncertainty, yes."),
            answer(f"T-{n}d", f"C-{n}", start + 6, "Yes."),
        ]
    await seed(store, turns[:8])
    phrase = "nation uncertainty"
    gateway.script(
        "sleep_light",
        reply(
            [
                decision("T-0a", phrase, "Knightian uncertainty", "claude_resolved"),
                decision("T-1a", phrase, "Knightian uncertainty", "claude_resolved"),
            ]
        ),
    )
    await curator.run()
    [candidate] = await store.lexicon.aliases("owner", ["candidate"])
    assert candidate.n_conversations == 2
    await seed(store, turns[8:])
    gateway.script(
        "sleep_light",
        reply([decision("T-2a", phrase, "Knightian uncertainty", "claude_resolved")]),
    )
    await curator.run()
    [active] = await store.lexicon.aliases("owner", ["active"])
    assert active.alias == phrase


@pytest.mark.parametrize(
    ("heard", "phrase"),
    [
        ("What is night uncertainty?", "night uncertainty"),
        ("What is night in uncertainty?", "night in uncertainty"),
        ("What is nation uncertainty?", "nation uncertainty"),
    ],
)
async def test_an_ordinary_word_mishearing_becomes_a_phrase_alias(
    store: MemoryStore,
    gateway: FakeClaudeGateway,
    curator: LexiconCurator,
    matcher: LexiconMatcher,
    heard: str,
    phrase: str,
):
    await store.lexicon.upsert_term(term("Knightian"))
    turns = []
    for n in range(3):
        turns += [
            voice(f"T-{n}a", f"C-{n}", 100.0 * (n + 1), heard),
            answer(f"T-{n}b", f"C-{n}", 100.0 * (n + 1) + 2, "Knightian uncertainty has no odds."),
        ]
    await seed(store, turns)
    meant = "Knightian uncertainty"
    gateway.script(
        "sleep_light",
        reply([decision(f"T-{n}a", phrase, meant, "claude_resolved") for n in range(3)]),
    )
    await curator.run()
    [cited] = [t for t in await store.lexicon.terms("shared", ["active"]) if t.term == meant]
    assert (cited.source, cited.kind) == ("cited", "phrase")
    [learned] = await store.lexicon.aliases("owner", ["active"])
    assert (learned.alias, learned.term_id, learned.n_conversations) == (phrase, cited.term_id, 3)
    matcher.load(
        await store.lexicon.terms("shared", ["active"]),
        await store.lexicon.aliases("owner", ["active"]),
    )
    [applied] = matcher.correct(final(heard)).corrections
    assert (applied.method, applied.term) == ("alias", meant)
    assert matcher.correct(final(heard)).text == "What is Knightian uncertainty?"
    for untouched in ("Good night, Jarvis.", "The nation voted on it.", "Good night."):
        assert matcher.correct(final(untouched)) == final(untouched)


async def test_one_conversation_leaves_the_phrase_alias_a_candidate(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await store.lexicon.upsert_term(term("Knightian"))
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "what is night uncertainty"),
            answer("T-2", "C-1", 102.0, "Knightian uncertainty is risk without odds."),
        ],
    )
    gateway.script(
        "sleep_light",
        reply([decision("T-1", "night uncertainty", "Knightian uncertainty", "claude_resolved")]),
    )
    await curator.run()
    [candidate] = await store.lexicon.aliases("owner", ["candidate"])
    assert candidate.alias == "night uncertainty"


async def test_a_phrase_absent_from_the_answer_writes_nothing(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await store.lexicon.upsert_term(term("Knightian"))
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "what is night uncertainty"),
            answer("T-2", "C-1", 102.0, "It is a kind of risk."),
        ],
    )
    gateway.script(
        "sleep_light",
        reply([decision("T-1", "night uncertainty", "Knightian uncertainty", "claude_resolved")]),
    )
    await curator.run()
    assert await store.lexicon.aliases("owner", ["candidate", "active"]) == []
    assert await revisions(store) == []


async def test_a_span_outside_the_heard_word_runs_writes_nothing(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await store.lexicon.upsert_term(term("Jarvis"))
    await seed(
        store,
        [voice("T-1", "C-1", 100.0, "as Jervis, so"), answer("T-2", "C-1", 102.0, "Jarvis.")],
    )
    gateway.script("sleep_light", reply([decision("T-1", "ervis", "Jarvis", "claude_resolved")]))
    await curator.run()
    assert await store.lexicon.aliases("owner", ["candidate", "active"]) == []


async def test_saying_a_known_term_promotes_it(
    store: MemoryStore,
    gateway: FakeClaudeGateway,
    curator: LexiconCurator,
    matcher: LexiconMatcher,
):
    known = [term("Mukherjee", "known", source="wiki"), term("uncertainty", "known", source="wiki")]
    for record in known:
        await store.lexicon.upsert_term(record)
    matcher.load(known, [])
    gateway.script("sleep_light", reply([]))
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "What did Mukherjee say about uncertainty?"),
            answer("T-2", "C-1", 102.0, "A lot."),
        ],
    )
    await curator.run()
    [promoted] = await store.lexicon.terms("shared", ["active"])
    assert (promoted.term, promoted.hits) == ("Mukherjee", 1)
    assert [t.term for t in await store.lexicon.terms("shared", ["known"])] == ["uncertainty"]
    assert await revisions(store) == [("promote", "curator")]


async def test_every_answered_turn_reaches_the_model_in_full(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "Good night, how are you?"),
            answer("T-2", "C-1", 102.0, "Well."),
            voice("T-3", "C-1", 104.0, "Unanswered Zorblick?"),
        ],
    )
    gateway.script("sleep_light", reply([]))
    await curator.run()
    [prompt] = gateway.sessions[0].prompts
    assert "[Person: Denis]: Good night, how are you?\n" in prompt
    assert "[T-3]" not in prompt
    assert await store.kv.get("lexicon.through_ts") == "100.0"
    assert await revisions(store) == []


async def test_without_an_answered_turn_the_pass_does_nothing(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await seed(store, [voice("T-1", "C-1", 100.0, "Unanswered Zorblick?")])
    await curator.run()
    assert gateway.opens == []
    assert await store.kv.get("lexicon.through_ts") is None


async def test_a_spent_budget_leaves_the_watermark(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    gateway.denied.add("sleep_light")
    await seed(
        store,
        [voice("T-1", "C-1", 100.0, "Ask Zorblick."), answer("T-2", "C-1", 102.0, "Sure.")],
    )
    await curator.run()
    assert gateway.opens == []
    assert await store.kv.get("lexicon.through_ts") is None


async def test_a_guests_alias_is_stored_under_the_guest_and_its_prompt_line_names_the_guest(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    guest = Person(person_id="PN-G", name=None, guest_number=1, created_ts=1.0, last_spoken_ts=None)
    await store.persons.add(guest)
    await store.lexicon.upsert_term(term("Jarvis"))
    await seed(
        store,
        [
            jervis("T-1", "C-1", 100.0, person_id="PN-G"),
            answer("T-2", "C-1", 102.0, "I am Jarvis."),
        ],
    )
    gateway.script("sleep_light", reply([decision("T-1", "Jervis", "Jarvis", "owner_corrected")]))
    await curator.run()
    assert f"[Guest 1]: {HEARD}\n" in gateway.sessions[0].prompts[0]
    assert await store.lexicon.aliases("owner", ["active", "candidate"]) == []
    [learned] = await store.lexicon.aliases("PN-G", ["active"])
    assert (learned.alias, learned.person_id) == ("Jervis", "PN-G")
    assert {person for person in await revision_people(store)} == {"PN-G"}


async def test_a_turn_of_an_unknown_person_is_curated_with_an_unnamed_speaker(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "Ask Zorblick.", person_id="PN-GONE"),
            answer("T-2", "C-1", 102.0, "Sure."),
        ],
    )
    gateway.script("sleep_light", reply([]))
    await curator.run()
    [prompt] = gateway.sessions[0].prompts
    assert "[Guest]: Ask Zorblick.\n" in prompt
    assert await store.kv.get("lexicon.through_ts") == "100.0"


async def revision_people(store: MemoryStore) -> list[str]:
    rows = await store.database.run(
        lambda connection: connection.execute("SELECT person_id FROM lexicon_revisions").fetchall()
    )
    return [row[0] for row in rows]


async def test_a_turn_starting_at_the_watermark_enters_the_next_pass(
    store: MemoryStore, gateway: FakeClaudeGateway, curator: LexiconCurator
):
    await seed(
        store,
        [
            voice("T-1", "C-1", 100.0, "Ask Zorblick."),
            answer("T-2", "C-1", 102.0, "Sure."),
            voice("T-3", "C-2", 100.0, "Ask Quuxen."),
        ],
    )
    gateway.script("sleep_light", reply([]))
    await curator.run()
    assert await store.kv.get("lexicon.through_ts") == "100.0"
    assert await store.kv.get("lexicon.through_ids") == '["T-1"]'
    await store.turns.append(answer("T-4", "C-2", 102.0, "Yes."))
    gateway.script("sleep_light", reply([]))
    await curator.run()
    second = gateway.sessions[1].prompts[0]
    assert "Ask Quuxen." in second
    assert "Ask Zorblick." not in second
    gateway.script("sleep_light", reply([]))
    await curator.run()
    assert len(gateway.sessions) == 2
    assert await store.kv.get("lexicon.through_ids") == '["T-1", "T-3"]'
