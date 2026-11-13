from jarvis.contracts import MemoryOp
from jarvis.lessons.promotion_policy import PromotionPolicy
from jarvis.lessons.rule_writer import RuleWriter

DAY = 86_400.0


def writer(store, config):
    return RuleWriter(store, PromotionPolicy(config.lessons), "sonnet")


def observation(text: str, **attrs) -> MemoryOp:
    return MemoryOp(
        op="add",
        kind="preference",
        target_id=None,
        text=text,
        attrs={
            "stage": "observation",
            "explicit": True,
            "about": "style",
            "scope_tags": ["voice"],
            "version": 1,
            "quote": text,
            "turn_id": "T-1",
            "polarity": "rule",
            "relation": None,
            **attrs,
        },
        importance=0.5,
        confidence=None,
        scope=None,
    )


def candidate(observation_ids: list[str], **attrs) -> MemoryOp:
    return MemoryOp(
        op="add",
        kind="preference",
        target_id=None,
        text="Keep answers short.",
        attrs={
            "stage": "candidate",
            "explicit": True,
            "about": "style",
            "scope_tags": ["voice"],
            "version": 1,
            "quote": "Keep answers short.",
            "turn_id": "T-1",
            "polarity": "rule",
            "observation_ids": observation_ids,
            "first_seen_ts": 0.0,
            "last_support_ts": 0.0,
            "times_applied": 0,
            "times_violated": 0,
            "helpful": 0,
            "harmful": 0,
            "contradictions_open": 0,
            **attrs,
        },
        importance=0.8,
        confidence=0.8,
        scope=None,
    )


async def test_revise_appends_a_revision_with_the_given_author_and_effort(store, config):
    [rule_id] = await store.memories.apply([candidate([])], "lessons", "S-1")
    rules = writer(store, config)
    async with store.pass_scope(None, None) as scope:
        await rules.revise(
            scope,
            rule_id,
            "create",
            1,
            "the owner asked",
            None,
            "Keep answers short.",
            {"stage": "candidate"},
            [],
            100.0,
            "J-1",
            author="consolidator:nightly",
            effort="medium",
        )
    [revision] = await store.revisions.history(rule_id)
    assert (revision.author, revision.model, revision.effort) == (
        "consolidator:nightly",
        "sonnet",
        "medium",
    )
    assert (revision.op, revision.version, revision.reason) == ("create", 1, "the owner asked")
    assert revision.new_text == "Keep answers short."


async def test_promote_applies_the_policys_changes_and_revisions(store, config):
    observation_ids = await store.memories.apply(
        [observation("Short answers please."), observation("Keep it brief.", relation="supports")],
        "lessons",
        "S-1",
    )
    [candidate_id] = await store.memories.apply(
        [candidate(observation_ids)], "lessons", "S-2"
    )
    rules = writer(store, config)
    async with store.pass_scope(None, None) as scope:
        assert await rules.promote(
            scope, "J-1", 0.0, author="consolidator:nightly", effort="medium"
        ) == 1
    [rule] = [
        memory
        for memory in await store.memories.by_kind(["preference"])
        if memory.attrs["stage"] != "observation"
    ]
    assert rule.id != candidate_id
    assert (rule.attrs["stage"], rule.confidence) == ("principle", 0.9)
    history = await store.revisions.history(candidate_id)
    assert [(revision.op, revision.version) for revision in history] == [("promote", 2)]
    assert history[0].author == "consolidator:nightly"


async def test_an_expiry_retires_and_archives_the_candidate(store, config):
    [candidate_id] = await store.memories.apply(
        [candidate([], explicit=False)], "lessons", "S-1"
    )
    rules = writer(store, config)
    async with store.pass_scope(None, None) as scope:
        assert await rules.promote(
            scope, "J-1", 61 * DAY, author="consolidator:nightly", effort="medium"
        ) == 1
    assert await store.memories.by_kind(["preference"]) == []
    archived = await store.memories.by_kind(["preference"], status="archived")
    [expired] = [memory for memory in archived if memory.attrs.get("retired_reason") == "expired"]
    assert expired.supersedes_id == candidate_id
    history = await store.revisions.history(candidate_id)
    assert [(revision.op, revision.version) for revision in history] == [("retire", 2)]
