import json
import time
from typing import Any

from jarvis.contracts import MemoryOp
from jarvis.lessons.nightly_pass import LessonsNightlyPass
from jarvis.lessons.promotion_policy import PromotionPolicy
from jarvis.lessons.rule_writer import RuleWriter
from jarvis.workers.escalation_result import EscalationResult
from tests.fakes.owner import owner
from tests.personality.samples import rule
from tests.sleep.samples import reply, verdicts

CANDIDATE = {
    "group": "G-1",
    "same_rule": True,
    "text": "Lead with the figure, then explain it.",
    "rule_reason": "he reads the figure first",
    "reason": "one standing wish",
}


def observation(text: str, conversation_id: str = "C-1", kind: str = "preference") -> MemoryOp:
    return MemoryOp(
        op="add",
        kind=kind,
        target_id=None,
        text=text,
        attrs={
            "stage": "observation",
            "explicit": False,
            "about": "style",
            "scope_tags": ["voice"],
            "version": 1,
            "quote": text,
            "turn_id": "T-1",
            "polarity": "dislike",
            "relation": None,
            "error_class": None,
            "what_went_wrong": None,
            "conversation_id": conversation_id,
        },
        importance=0.5,
        confidence=None,
        scope=None,
    )


def nightly(config, gateway, store, bus, escalate=None) -> LessonsNightlyPass:
    writer = RuleWriter(
        store, PromotionPolicy(config.lessons), config.claude.roles["lessons"]
    )
    return LessonsNightlyPass(gateway, store, bus, owner(), config, writer, escalate)


async def two_observations(store) -> list[str]:
    return await store.memories.apply(
        [observation("Lead with the figure."), observation("Lead with the figure.")],
        "lessons",
        "S-1",
    )


async def active_rules(store):
    return [
        memory
        for memory in await store.memories.by_kind(["preference", "lesson"])
        if memory.attrs["stage"] != "observation"
    ]


async def test_a_same_rule_group_becomes_an_inferred_candidate_with_its_evidence(
    store, gateway, bus, config
):
    observation_ids = await two_observations(store)
    gateway.script(
        "lessons",
        reply({"candidates": [CANDIDATE], "principles": [], "escalate": []}),
    )
    gateway.script("verifier", reply(verdicts(1)))
    await nightly(config, gateway, store, bus).run()
    [candidate] = await active_rules(store)
    assert candidate.text == CANDIDATE["text"]
    assert candidate.confidence == 0.5
    assert candidate.attrs["stage"] == "candidate"
    assert candidate.attrs["explicit"] is False
    assert candidate.attrs["observation_ids"] == observation_ids
    assert (candidate.attrs["explicit_support"], candidate.attrs["inferred_support"]) == (0, 2)
    assert candidate.attrs["n_sessions"] == 1
    assert candidate.attrs["rule_reason"] == CANDIDATE["rule_reason"]
    history = await store.revisions.history(candidate.id)
    assert [(revision.op, revision.author, revision.effort) for revision in history] == [
        ("create", "consolidator:nightly", "medium")
    ]


async def test_a_group_judged_different_writes_nothing(store, gateway, bus, config):
    await two_observations(store)
    gateway.script(
        "lessons",
        reply(
            {
                "candidates": [
                    {
                        "group": "G-1",
                        "same_rule": False,
                        "text": None,
                        "rule_reason": None,
                        "reason": "two wishes",
                    }
                ],
                "principles": [],
                "escalate": [],
            }
        ),
    )
    await nightly(config, gateway, store, bus).run()
    assert await active_rules(store) == []
    assert [opened["role"] for opened in gateway.opens] == ["lessons"]


async def test_an_unsupported_candidate_text_is_dropped(store, gateway, bus, config):
    await two_observations(store)
    gateway.script(
        "lessons",
        reply({"candidates": [CANDIDATE], "principles": [], "escalate": []}),
    )
    gateway.script("verifier", reply(verdicts(1, unsupported=[0])))
    await nightly(config, gateway, store, bus).run()
    assert await active_rules(store) == []
    assert [opened["role"] for opened in gateway.opens] == ["lessons", "verifier"]


async def test_a_principle_gets_its_general_wording_once(store, gateway, bus, config):
    [observation_id] = await store.memories.apply(
        [observation("Lead with the figure.")], "lessons", "S-1"
    )
    [principle_id] = await store.memories.apply(
        [
            rule(
                "Lead with the figure.",
                explicit_support=1,
                inferred_support=0,
                observation_ids=[observation_id],
                version=1,
                polarity="dislike",
                explicit=True,
                first_seen_ts=0.0,
                last_support_ts=0.0,
                times_applied=0,
                times_violated=0,
                last_violated_ts=None,
                helpful=0,
                harmful=0,
                contradictions_open=0,
            )
        ],
        "lessons",
        "S-2",
    )
    gateway.script(
        "lessons",
        reply(
            {
                "candidates": [],
                "principles": [
                    {
                        "rule_id": principle_id,
                        "text": "Lead with the figure; the explanation follows.",
                        "rule_reason": "the figure is what he reads first",
                    }
                ],
                "escalate": [],
            }
        ),
    )
    gateway.script("verifier", reply(verdicts(1)))
    nightly_pass = nightly(config, gateway, store, bus)
    await nightly_pass.run()
    [worded] = await active_rules(store)
    assert worded.text == "Lead with the figure; the explanation follows."
    assert (worded.attrs["version"], worded.attrs["worded_version"]) == (2, 2)
    history = await store.revisions.history(principle_id)
    assert [(revision.op, revision.version) for revision in history] == [("reword", 2)]
    opened = len(gateway.opens)
    await nightly_pass.run()
    assert len(gateway.opens) == opened


async def test_an_escalated_group_takes_the_opus_answer(store, gateway, bus, config):
    await two_observations(store)
    requests = []

    async def escalate(request):
        requests.append(request)
        return EscalationResult(
            escalation_id=request.escalation_id,
            answer=json.dumps(CANDIDATE),
            cost_usd=0.02,
        )

    gateway.script(
        "lessons",
        reply(
            {
                "candidates": [],
                "principles": [],
                "escalate": [
                    {"item": "G-1", "question": "Is it one rule?", "reason": "unclear"}
                ],
            }
        ),
    )
    gateway.script("verifier", reply(verdicts(1)))
    await nightly(config, gateway, store, bus, escalate).run()
    [candidate] = await active_rules(store)
    assert candidate.text == CANDIDATE["text"]
    [request] = requests
    assert (request.origin_role, request.effort) == ("lessons", "high")
    assert "G-1" in request.evidence
    assert "Reply with one JSON object" in request.evidence


async def test_the_budget_refusal_writes_nothing(store, gateway, bus, config):
    await two_observations(store)
    gateway.denied.add("lessons")
    await nightly(config, gateway, store, bus).run()
    assert gateway.opens == []
    assert await active_rules(store) == []


async def test_observations_of_a_retired_rule_stay_out_of_the_groups(store, gateway, bus, config):
    from tests.lessons.test_weekly_pass import principle

    observation_ids = await two_observations(store)
    [rule_id] = await store.memories.apply(
        [principle("Lead with the figure.", observation_ids=observation_ids)],
        "lessons",
        "S-2",
    )
    [retired_id] = await store.memories.apply(
        [
            MemoryOp(
                op="update",
                kind="preference",
                target_id=rule_id,
                text=None,
                attrs={
                    "retired_reason": "harmful",
                    "version": 2,
                    "principle_id": rule_id,
                },
                importance=None,
                confidence=None,
                scope=None,
            )
        ],
        "lessons",
        "S-3",
    )
    await store.memories.apply(
        [
            MemoryOp(
                op="archive",
                kind="preference",
                target_id=retired_id,
                text=None,
                importance=None,
                confidence=None,
                scope=None,
            )
        ],
        "lessons",
        "S-4",
    )
    await nightly(config, gateway, store, bus).run()
    assert gateway.opens == []
    assert await active_rules(store) == []


async def test_observations_of_a_superseded_version_still_count_through_the_active_rule(
    store, gateway, bus, config
):
    [observation_id] = await store.memories.apply(
        [observation("Lead with the figure.")], "lessons", "S-1"
    )
    [candidate_id] = await store.memories.apply(
        [
            rule(
                "Lead with the figure.",
                stage="candidate",
                observation_ids=[observation_id],
                first_seen_ts=time.time(),
                times_applied=0,
            )
        ],
        "lessons",
        "S-2",
    )
    [successor_id] = await store.memories.apply(
        [
            MemoryOp(
                op="update",
                kind="preference",
                target_id=candidate_id,
                text=None,
                attrs={"version": 2},
                importance=None,
                confidence=None,
                scope=None,
            )
        ],
        "lessons",
        "S-3",
    )
    await nightly(config, gateway, store, bus).run()
    assert gateway.opens == []
    assert [memory.id for memory in await active_rules(store)] == [successor_id]


async def test_a_forgotten_rule_keeps_its_observations_covered(store, gateway, bus, config):
    from tests.lessons.test_weekly_pass import principle

    covered_id, left_id, also_id = await store.memories.apply(
        [observation("Lead with the figure.") for _ in range(3)],
        "lessons",
        "S-1",
    )
    [rule_id] = await store.memories.apply(
        [principle("Lead with the figure.", observation_ids=[covered_id])],
        "lessons",
        "S-2",
    )
    await store.memories.forget(rule_id, time.time(), "T-9")
    gateway.script(
        "lessons",
        reply({"candidates": [], "principles": [], "escalate": []}),
    )
    await nightly(config, gateway, store, bus).run()
    group_prompt = gateway.sessions[0].prompts[0]
    assert covered_id not in group_prompt
    assert left_id in group_prompt
    assert also_id in group_prompt


def observed(text: str, kind: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "text": text,
        "status": "active",
        "attrs": {
            "stage": "observation",
            "explicit": False,
            "about": "style",
            "scope_tags": ["voice"],
            "version": 1,
            "quote": text,
            "turn_id": "T-1",
            "polarity": "dislike",
            "relation": None,
            "error_class": None,
            "what_went_wrong": None,
            "conversation_id": "C-1",
            "source": "owner",
        },
    }


PRINCIPLE_ATTRS = {
    "stage": "principle",
    "about": "style",
    "scope_tags": ["global"],
    "explicit": True,
    "explicit_support": 1,
    "inferred_support": 0,
    "observation_ids": ["M3"],
    "version": 1,
    "polarity": "dislike",
    "first_seen_ts": 0.0,
    "last_support_ts": 0.0,
    "times_applied": 0,
    "times_violated": 0,
    "last_violated_ts": None,
    "helpful": 0,
    "harmful": 0,
    "contradictions_open": 0,
    "source": "owner",
}
WORDED_ATTRS = {
    **PRINCIPLE_ATTRS,
    "version": 2,
    "worded_version": 2,
    "rule_reason": "he opens the page next",
    "principle_id": "M4",
}
CANDIDATE_ATTRS = {
    "stage": "candidate",
    "explicit": False,
    "about": "style",
    "scope_tags": ["voice"],
    "version": 1,
    "quote": "Lead with the figure.",
    "turn_id": "T-1",
    "polarity": "dislike",
    "what_went_wrong": None,
    "error_class": None,
    "rule_reason": "he reads the figure first",
    "examples": [],
    "observation_ids": ["M1", "M2"],
    "explicit_support": 0,
    "inferred_support": 2,
    "n_sessions": 1,
    "first_seen_ts": 1762809240.0,
    "last_support_ts": 1762809240.0,
    "times_applied": 0,
    "times_violated": 0,
    "last_violated_ts": None,
    "helpful": 0,
    "harmful": 0,
    "contradictions_open": 0,
    "retired_reason": None,
}
NIGHTLY_ROWS = {
    "memories": [
        {"id": "M1", **observed("Lead with the figure.", "preference")},
        {"id": "M2", **observed("Lead with the figure.", "preference")},
        {"id": "M3", **observed("Name the page path.", "lesson")},
        {
            "id": "M4",
            "kind": "lesson",
            "text": "Name the page path.",
            "status": "archived",
            "attrs": PRINCIPLE_ATTRS,
        },
        {
            "id": "M5",
            "kind": "preference",
            "text": "Lead with the figure, then explain it.",
            "status": "active",
            "attrs": {**CANDIDATE_ATTRS, "source": "owner"},
        },
        {
            "id": "M6",
            "kind": "lesson",
            "text": "Name the page path before quoting it.",
            "status": "active",
            "attrs": WORDED_ATTRS,
        },
    ],
    "revisions": [
        {
            "principle_id": "M5",
            "version": 1,
            "op": "create",
            "author": "consolidator:nightly",
            "effort": "medium",
            "reason": "one standing wish",
            "old_text": None,
            "new_text": "Lead with the figure, then explain it.",
            "old_attrs": None,
            "new_attrs": CANDIDATE_ATTRS,
            "parent_ids": [],
            "observation_ids": ["M1", "M2"],
            "ts": 1762809240.0,
        },
        {
            "principle_id": "M4",
            "version": 2,
            "op": "reword",
            "author": "consolidator:nightly",
            "effort": "medium",
            "reason": "he opens the page next",
            "old_text": "Name the page path.",
            "new_text": "Name the page path before quoting it.",
            "old_attrs": PRINCIPLE_ATTRS,
            "new_attrs": WORDED_ATTRS,
            "parent_ids": [],
            "observation_ids": ["M3"],
            "ts": 1762809240.0,
        },
    ],
}


