import json
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest
from loguru import logger

from jarvis.contracts import MemoryOp
from jarvis.lessons import weekly_pass
from jarvis.lessons.promotion_policy import PromotionPolicy
from jarvis.lessons.rule_writer import RuleWriter
from jarvis.lessons.weekly_pass import VIOLATIONS_KEY, LessonsWeeklyPass
from jarvis.memory import memory_repository
from jarvis.workers.escalation_result import EscalationResult
from tests.fakes.owner import owner
from tests.lessons.test_nightly_pass import NOW, nightly, stored_rows
from tests.personality.samples import rule
from tests.sleep.samples import reply, verdicts


def observation(
    text: str, relation: str | None = None, explicit: bool = False
) -> MemoryOp:
    return MemoryOp(
        op="add",
        kind="preference",
        target_id=None,
        text=text,
        attrs={
            "stage": "observation",
            "explicit": explicit,
            "about": "style",
            "scope_tags": ["voice"],
            "version": 1,
            "quote": text,
            "turn_id": "T-1",
            "polarity": "rule",
            "relation": relation,
            "error_class": None,
            "what_went_wrong": None,
            "conversation_id": "C-1",
        },
        importance=0.5,
        confidence=None,
        scope=None,
    )


def principle(text: str, **attrs) -> MemoryOp:
    defaults = {
        "stage": "principle",
        "explicit": False,
        "explicit_support": 0,
        "inferred_support": 3,
        "n_sessions": 2,
        "first_seen_ts": 0.0,
        "last_support_ts": 0.0,
        "times_applied": 0,
        "times_violated": 0,
        "last_violated_ts": None,
        "helpful": 0,
        "harmful": 0,
        "contradictions_open": 0,
        "version": 1,
        "observation_ids": [],
        "polarity": "rule",
        "examples": [],
    }
    return rule(text, **{**defaults, **attrs})


def weekly(config, gateway, store, bus, escalate=None) -> LessonsWeeklyPass:
    writer = RuleWriter(
        store, PromotionPolicy(config.lessons), config.claude.roles["lessons"]
    )
    return LessonsWeeklyPass(gateway, store, bus, owner(), config, writer, escalate)


async def active_rules(store):
    return [
        memory
        for memory in await store.memories.by_kind(["preference", "lesson"])
        if memory.attrs["stage"] != "observation"
    ]


def reword(rule_id: str, text: str, observation_ids: list[str]) -> dict:
    return {
        "op": "reword",
        "rule_ids": [rule_id],
        "texts": [text],
        "observation_ids": observation_ids,
        "reason": "his words ask for it",
    }


async def test_a_reword_supersedes_the_rule_with_a_revision(store, gateway, bus, config):
    [observation_id] = await store.memories.apply(
        [observation("Lead with the figure.")], "lessons", "S-1"
    )
    [rule_id] = await store.memories.apply(
        [principle("Keep answers short.", observation_ids=[observation_id])],
        "lessons",
        "S-2",
    )
    gateway.script(
        "lessons",
        reply({"decisions": [reword(rule_id, "Lead with the figure.", [observation_id])]}),
    )
    gateway.script("verifier", reply(verdicts(1)))
    await weekly(config, gateway, store, bus).run()
    [active] = await active_rules(store)
    assert (active.text, active.attrs["version"]) == ("Lead with the figure.", 2)
    assert active.supersedes_id == rule_id
    history = await store.revisions.history(rule_id)
    assert [(revision.op, revision.version) for revision in history] == [("reword", 2)]
    assert history[0].new_text == "Lead with the figure."


async def test_a_merge_of_flagged_rules_archives_the_parents_and_records_them(
    store, gateway, bus, config
):
    [first] = await store.memories.apply(
        [principle("Keep answers short.", times_applied=2, confidence=0.7)], "lessons", "S-1"
    )
    [second] = await store.memories.apply(
        [principle("Keep answers short.", times_applied=3, confidence=0.8)], "lessons", "S-2"
    )
    gateway.script(
        "lessons",
        reply(
            {
                "decisions": [
                    {
                        "op": "merge",
                        "rule_ids": [first, second],
                        "texts": ["Keep answers short and plain."],
                        "observation_ids": [],
                        "reason": "one rule",
                    }
                ]
            }
        ),
    )
    gateway.script("verifier", reply(verdicts(1)))
    await weekly(config, gateway, store, bus).run()
    [merged] = await active_rules(store)
    assert merged.text == "Keep answers short and plain."
    assert merged.attrs["stage"] == "principle"
    assert merged.attrs["times_applied"] == 5
    assert merged.confidence == 0.8
    for parent in (first, second):
        assert (await store.memories.get([parent]))[0].status == "archived"
        [revision] = await store.revisions.history(parent)
        assert (revision.op, revision.version) == ("retire", 2)
    [history] = await store.revisions.history(merged.id)
    assert history.op == "merge"
    assert set(history.parent_ids) == {first, second}


async def test_a_merge_of_rules_not_flagged_close_is_refused(store, gateway, bus, config):
    [first] = await store.memories.apply(
        [principle("Keep answers short.")], "lessons", "S-1"
    )
    [second] = await store.memories.apply(
        [principle("Name the page path.")], "lessons", "S-2"
    )
    gateway.script(
        "lessons",
        reply(
            {
                "decisions": [
                    {
                        "op": "merge",
                        "rule_ids": [first, second],
                        "texts": ["Keep answers short."],
                        "observation_ids": [],
                        "reason": "one rule",
                    }
                ]
            }
        ),
    )
    await weekly(config, gateway, store, bus).run()
    texts = {memory.text for memory in await active_rules(store)}
    assert texts == {"Keep answers short.", "Name the page path."}
    assert [opened["role"] for opened in gateway.opens] == ["lessons"]


async def test_a_split_keeps_the_rule_and_adds_the_scoped_one(store, gateway, bus, config):
    [rule_id] = await store.memories.apply(
        [principle("Keep answers short.")], "lessons", "S-1"
    )
    gateway.script(
        "lessons",
        reply(
            {
                "decisions": [
                    {
                        "op": "split",
                        "rule_ids": [rule_id],
                        "texts": ["Keep answers short in voice.", "Keep answers short in text."],
                        "observation_ids": [],
                        "reason": "two scopes",
                    }
                ]
            }
        ),
    )
    gateway.script("verifier", reply(verdicts(2)))
    await weekly(config, gateway, store, bus).run()
    active = await active_rules(store)
    by_text = {memory.text: memory for memory in active}
    assert set(by_text) == {
        "Keep answers short in voice.",
        "Keep answers short in text.",
    }
    assert by_text["Keep answers short in voice."].attrs["version"] == 2
    scoped = by_text["Keep answers short in text."]
    assert (scoped.attrs["version"], scoped.attrs["split_from"]) == (1, rule_id)
    [first_history] = await store.revisions.history(rule_id)
    assert (first_history.op, first_history.parent_ids) == ("split", [rule_id])
    [scoped_history] = await store.revisions.history(scoped.id)
    assert (scoped_history.op, scoped_history.parent_ids) == ("split", [rule_id])


async def test_a_retire_archives_with_its_reason(store, gateway, bus, config):
    [rule_id] = await store.memories.apply(
        [principle("Keep answers short.")], "lessons", "S-1"
    )
    gateway.script(
        "lessons",
        reply(
            {
                "decisions": [
                    {
                        "op": "retire",
                        "rule_ids": [rule_id],
                        "retired_reason": "dormant",
                        "observation_ids": [],
                        "reason": "its situation stays away",
                    }
                ]
            }
        ),
    )
    await weekly(config, gateway, store, bus).run()
    assert await active_rules(store) == []
    archived = await store.memories.by_kind(["preference"], status="archived")
    [retired] = [
        memory for memory in archived if memory.attrs.get("retired_reason") == "dormant"
    ]
    assert retired.supersedes_id == rule_id
    [history] = await store.revisions.history(rule_id)
    assert (history.op, history.version) == ("retire", 2)


async def test_an_explicit_rule_changes_only_with_an_explicit_observation_cited(
    store, gateway, bus, config
):
    [observation_id] = await store.memories.apply(
        [observation("Lead with the figure.", explicit=True)], "lessons", "S-1"
    )
    [rule_id] = await store.memories.apply(
        [
            principle(
                "Keep answers short.",
                explicit=True,
                explicit_support=1,
                observation_ids=[observation_id],
            )
        ],
        "lessons",
        "S-2",
    )
    gateway.script(
        "lessons", reply({"decisions": [reword(rule_id, "Lead with the figure.", [])]})
    )
    await weekly(config, gateway, store, bus).run()
    [unchanged] = await active_rules(store)
    assert (unchanged.id, unchanged.text) == (rule_id, "Keep answers short.")
    gateway.script(
        "lessons",
        reply(
            {"decisions": [reword(rule_id, "Lead with the figure.", [observation_id])]}
        ),
    )
    gateway.script("verifier", reply(verdicts(1)))
    await weekly(config, gateway, store, bus).run()
    [changed] = await active_rules(store)
    assert changed.text == "Lead with the figure."


async def test_a_decision_naming_an_unknown_rule_is_refused(store, gateway, bus, config):
    await store.memories.apply([principle("Keep answers short.")], "lessons", "S-1")
    gateway.script(
        "lessons", reply({"decisions": [reword("M-404", "New text.", [])]})
    )
    await weekly(config, gateway, store, bus).run()
    [active] = await active_rules(store)
    assert active.text == "Keep answers short."
    assert [opened["role"] for opened in gateway.opens] == ["lessons"]


async def test_the_violation_flag_counts_recent_violations_and_new_self_detected_ones(
    store, gateway, bus, config
):
    [violation_id] = await store.memories.apply(
        [observation("That date is wrong.", relation="violates")], "lessons", "S-1"
    )
    [flagged_id] = await store.memories.apply(
        [
            principle(
                "Open the page before quoting a date.",
                observation_ids=[violation_id],
                times_violated=4,
            )
        ],
        "lessons",
        "S-2",
    )
    [quiet_id] = await store.memories.apply(
        [principle("Name the page path.", times_violated=4)], "lessons", "S-3"
    )
    gateway.script("lessons", reply({"decisions": []}))
    await weekly(config, gateway, store, bus).run()
    prompt = gateway.sessions[0].prompts[0]
    assert prompt.count("violated recently") == 1
    flagged_block = prompt.split(f"[{flagged_id}]", 1)[1].split("\n\n", 1)[0]
    quiet_block = prompt.split(f"[{quiet_id}]", 1)[1].split("\n\n", 1)[0]
    assert "violated recently" in flagged_block
    assert "violated recently" not in quiet_block


async def test_the_violation_counts_are_stored_for_next_week(store, gateway, bus, config):
    [rule_id] = await store.memories.apply(
        [principle("Keep answers short.", times_violated=5)], "lessons", "S-1"
    )
    gateway.script("lessons", reply({"decisions": []}))
    await weekly(config, gateway, store, bus).run()
    stored = json.loads(await store.kv.get(VIOLATIONS_KEY))
    assert stored == {rule_id: 5}


async def test_a_second_decision_on_one_rule_is_refused_and_the_first_applies(
    store, gateway, bus, config
):
    [observation_id] = await store.memories.apply(
        [observation("Lead with the figure.")], "lessons", "S-1"
    )
    [rule_id] = await store.memories.apply(
        [principle("Keep answers short.", observation_ids=[observation_id])],
        "lessons",
        "S-2",
    )
    gateway.script(
        "lessons",
        reply(
            {
                "decisions": [
                    reword(rule_id, "Lead with the figure.", [observation_id]),
                    {
                        "op": "add_example",
                        "rule_ids": [rule_id],
                        "examples": ["Lead with the figure."],
                        "observation_ids": [observation_id],
                        "reason": "x",
                    },
                ]
            }
        ),
    )
    gateway.script("verifier", reply(verdicts(1)))
    infos = []
    sink = logger.add(infos.append, level="INFO", format="{message}")
    try:
        await weekly(config, gateway, store, bus).run()
    finally:
        logger.remove(sink)
    [active] = await active_rules(store)
    assert (active.text, active.attrs["version"]) == ("Lead with the figure.", 2)
    assert any(
        "Lessons weekly refuses add_example on" in line
        and "a rule is decided twice" in line
        for line in infos
    )


async def test_an_escalated_rule_takes_only_the_opus_answer(store, gateway, bus, config):
    [observation_id] = await store.memories.apply(
        [observation("Lead with the figure.")], "lessons", "S-1"
    )
    [rule_id] = await store.memories.apply(
        [principle("Keep answers short.", observation_ids=[observation_id])],
        "lessons",
        "S-2",
    )

    async def escalate(request):
        return EscalationResult(
            escalation_id=request.escalation_id,
            answer=json.dumps(
                reword(rule_id, "Opus text.", [observation_id])
                | {"retired_reason": None}
            ),
            cost_usd=0.1,
        )

    gateway.script(
        "lessons",
        reply(
            {
                "decisions": [reword(rule_id, "Reply text.", [observation_id])],
                "escalate": [{"item": rule_id, "question": "q", "reason": "r"}],
            }
        ),
    )
    gateway.script("verifier", reply(verdicts(1)))
    await weekly(config, gateway, store, bus, escalate).run()
    [active] = await active_rules(store)
    assert active.text == "Opus text."


async def test_a_weekly_reword_leaves_the_rule_worded(store, gateway, bus, config):
    [observation_id] = await store.memories.apply(
        [observation("Lead with the figure.")], "lessons", "S-1"
    )
    [rule_id] = await store.memories.apply(
        [
            principle(
                "Keep answers short.",
                observation_ids=[observation_id],
                worded_version=1,
            )
        ],
        "lessons",
        "S-2",
    )
    gateway.script(
        "lessons",
        reply({"decisions": [reword(rule_id, "Lead with the figure.", [observation_id])]}),
    )
    gateway.script("verifier", reply(verdicts(1)))
    await weekly(config, gateway, store, bus).run()
    lessons_queries = [
        opened for opened in gateway.opens if opened["role"] == "lessons"
    ]
    await nightly(config, gateway, store, bus).run()
    assert [
        opened for opened in gateway.opens if opened["role"] == "lessons"
    ] == lessons_queries
    [active] = await active_rules(store)
    assert active.text == "Lead with the figure."


async def test_a_merged_rule_and_a_split_rule_carry_their_worded_version(
    store, gateway, bus, config
):
    [first] = await store.memories.apply(
        [principle("Keep answers short.", times_applied=2, confidence=0.7)], "lessons", "S-1"
    )
    [second] = await store.memories.apply(
        [principle("Keep answers short.", times_applied=3, confidence=0.8)], "lessons", "S-2"
    )
    gateway.script(
        "lessons",
        reply(
            {
                "decisions": [
                    {
                        "op": "merge",
                        "rule_ids": [first, second],
                        "texts": ["Keep answers short and plain."],
                        "observation_ids": [],
                        "reason": "one rule",
                    }
                ]
            }
        ),
    )
    gateway.script("verifier", reply(verdicts(1)))
    await weekly(config, gateway, store, bus).run()
    [merged] = await active_rules(store)
    assert merged.attrs["worded_version"] == merged.attrs["version"]
    gateway.script(
        "lessons",
        reply(
            {
                "decisions": [
                    {
                        "op": "split",
                        "rule_ids": [merged.id],
                        "texts": [
                            "Keep answers short in voice.",
                            "Keep answers short in text.",
                        ],
                        "observation_ids": [],
                        "reason": "two scopes",
                    }
                ]
            }
        ),
    )
    gateway.script("verifier", reply(verdicts(2)))
    await weekly(config, gateway, store, bus).run()
    for active in await active_rules(store):
        assert active.attrs["worded_version"] == active.attrs["version"]


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> float:
    monkeypatch.setattr(weekly_pass, "time", SimpleNamespace(time=lambda: NOW))
    monkeypatch.setattr(memory_repository, "time", SimpleNamespace(time=lambda: NOW))
    return NOW


async def a_rule_and_its_evidence(store) -> tuple[str, str]:
    [observation_id] = await store.memories.apply(
        [observation("Lead with the figure.")], "lessons", "S-1"
    )
    [rule_id] = await store.memories.apply(
        [principle("Keep answers short.", observation_ids=[observation_id])],
        "lessons",
        "S-2",
    )
    return observation_id, rule_id


async def test_weekly_pass_asks_with_todays_options(
    store, gateway, bus, config, clock, tmp_path
):
    observation_id, rule_id = await a_rule_and_its_evidence(store)
    gateway.script("lessons", reply({"decisions": []}))
    await weekly(config, gateway, store, bus).run()
    assert gateway.opens[0] == {
        "role": "lessons",
        "effort": "medium",
        "job_id": f"lessons-weekly-{datetime.now().date().isoformat()}",
        "system_prompt": tmp_path / "run" / "prompts" / "lessons_weekly.md",
        "cwd": tmp_path / "run" / "lessons",
        "max_budget_usd": 2.5,
    }
    assert gateway.sessions[0].prompts == [
        f"Rules:\n[{rule_id}] preference | principle | explicit false | about style | "
        "scope global | confidence 0.7 | applied 0 | violated 0 | helpful 0 | harmful 0 | "
        '"Keep answers short."\n'
        f'{observation_id} | none | explicit false | 2025-11-10 | "Lead with the figure."'
    ]


OBSERVED_ATTRS = {
    "stage": "observation",
    "explicit": False,
    "about": "style",
    "scope_tags": ["voice"],
    "version": 1,
    "quote": "Lead with the figure.",
    "turn_id": "T-1",
    "polarity": "rule",
    "relation": None,
    "error_class": None,
    "what_went_wrong": None,
    "conversation_id": "C-1",
    "source": "owner",
}
RULE_ATTRS = {
    "stage": "principle",
    "about": "style",
    "scope_tags": ["global"],
    "explicit": False,
    "explicit_support": 0,
    "inferred_support": 3,
    "n_sessions": 2,
    "first_seen_ts": 0.0,
    "last_support_ts": 0.0,
    "times_applied": 0,
    "times_violated": 0,
    "last_violated_ts": None,
    "helpful": 0,
    "harmful": 0,
    "contradictions_open": 0,
    "version": 1,
    "observation_ids": ["M1"],
    "polarity": "rule",
    "examples": [],
    "source": "owner",
}
SECOND_RULE_ATTRS = {**RULE_ATTRS, "times_applied": 3, "observation_ids": []}


def row(memory_id: str, text: str, status: str, attrs: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": memory_id,
        "kind": "preference",
        "text": text,
        "status": status,
        "attrs": attrs,
    }


def revision(
    principle_id: str,
    version: int,
    op: str,
    texts: tuple[str | None, str],
    attrs: tuple[dict[str, Any] | None, dict[str, Any]],
    parent_ids: list[str],
) -> dict[str, Any]:
    return {
        "principle_id": principle_id,
        "version": version,
        "op": op,
        "author": "consolidator:weekly",
        "effort": "medium",
        "reason": "his words",
        "old_text": texts[0],
        "new_text": texts[1],
        "old_attrs": attrs[0],
        "new_attrs": attrs[1],
        "parent_ids": parent_ids,
        "observation_ids": ["M1"],
        "ts": 1762809240.0,
    }


SHORT = "Keep answers short."
FIRST_ROWS = [
    row("M1", "Lead with the figure.", "active", OBSERVED_ATTRS),
    row("M2", SHORT, "archived", RULE_ATTRS),
]
REWORDED = {**RULE_ATTRS, "version": 2, "worded_version": 2, "principle_id": "M2"}
EXAMPLED = {
    **RULE_ATTRS,
    "version": 2,
    "examples": ["Lead with the figure."],
    "worded_version": 2,
    "principle_id": "M2",
}
MERGED = {
    **RULE_ATTRS,
    "inferred_support": 6,
    "n_sessions": 4,
    "times_applied": 3,
    "worded_version": 1,
    "retired_reason": None,
}
SPLIT_OFF = {**RULE_ATTRS, "split_from": "M2", "worded_version": 1, "retired_reason": None}
RETIRED = {**RULE_ATTRS, "version": 2, "retired_reason": "dormant", "principle_id": "M2"}
WEEKLY_ROWS = {
    "reword": {
        "memories": [*FIRST_ROWS, row("M3", "Lead with the figure.", "active", REWORDED)],
        "revisions": [
            revision(
                "M2", 2, "reword", (SHORT, "Lead with the figure."), (RULE_ATTRS, REWORDED), []
            )
        ],
    },
    "add_example": {
        "memories": [*FIRST_ROWS, row("M3", SHORT, "active", EXAMPLED)],
        "revisions": [
            revision("M2", 2, "add_example", (SHORT, SHORT), (RULE_ATTRS, EXAMPLED), [])
        ],
    },
    "merge": {
        "memories": [
            *FIRST_ROWS,
            row("M3", SHORT, "archived", SECOND_RULE_ATTRS),
            row("M4", "Keep answers short and plain.", "active", MERGED),
            row(
                "M5",
                SHORT,
                "archived",
                {**RULE_ATTRS, "version": 2, "retired_reason": "superseded", "principle_id": "M2"},
            ),
            row(
                "M6",
                SHORT,
                "archived",
                {
                    **SECOND_RULE_ATTRS,
                    "version": 2,
                    "retired_reason": "superseded",
                    "principle_id": "M3",
                },
            ),
        ],
        "revisions": [
            revision(
                "M4", 1, "merge", (None, "Keep answers short and plain."), (None, MERGED),
                ["M2", "M3"],
            ),
            revision(
                "M2",
                2,
                "retire",
                (SHORT, SHORT),
                (RULE_ATTRS, {**RULE_ATTRS, "version": 2, "retired_reason": "superseded"}),
                [],
            ),
            revision(
                "M3",
                2,
                "retire",
                (SHORT, SHORT),
                (
                    SECOND_RULE_ATTRS,
                    {**SECOND_RULE_ATTRS, "version": 2, "retired_reason": "superseded"},
                ),
                [],
            ),
        ],
    },
    "split": {
        "memories": [
            *FIRST_ROWS,
            row("M3", "Keep answers short in voice.", "active", REWORDED),
            row("M4", "Keep answers short in text.", "active", SPLIT_OFF),
        ],
        "revisions": [
            revision(
                "M2", 2, "split", (SHORT, "Keep answers short in voice."), (RULE_ATTRS, REWORDED),
                ["M2"],
            ),
            revision(
                "M4", 1, "split", (None, "Keep answers short in text."), (None, SPLIT_OFF),
                ["M2"],
            ),
        ],
    },
    "retire": {
        "memories": [*FIRST_ROWS, row("M3", SHORT, "archived", RETIRED)],
        "revisions": [revision("M2", 2, "retire", (SHORT, SHORT), (RULE_ATTRS, RETIRED), [])],
    },
}


async def decision_scenario(store, op: str) -> tuple[dict[str, Any], int]:
    observation_id, rule_id = await a_rule_and_its_evidence(store)
    common = {"rule_ids": [rule_id], "observation_ids": [observation_id], "reason": "his words"}
    if op == "reword":
        return {"op": op, **common, "texts": ["Lead with the figure."]}, 1
    if op == "add_example":
        return {"op": op, **common, "examples": ["Lead with the figure."]}, 1
    if op == "split":
        texts = ["Keep answers short in voice.", "Keep answers short in text."]
        return {"op": op, **common, "texts": texts}, 2
    if op == "retire":
        return {"op": op, **common, "retired_reason": "dormant"}, 0
    [second_id] = await store.memories.apply(
        [principle("Keep answers short.", times_applied=3, confidence=0.8)], "lessons", "S-3"
    )
    common["rule_ids"].append(second_id)
    return {"op": op, **common, "texts": ["Keep answers short and plain."]}, 1


@pytest.mark.parametrize("op", ["reword", "add_example", "merge", "split", "retire"])
async def test_each_decision_writes_todays_rows(store, gateway, bus, config, clock, op):
    decision, checked = await decision_scenario(store, op)
    gateway.script("lessons", reply({"decisions": [decision]}))
    if checked:
        gateway.script("verifier", reply(verdicts(checked)))
    await weekly(config, gateway, store, bus).run()
    rows = await stored_rows(store)
    assert rows == WEEKLY_ROWS[op]
    assert json.dumps(rows) == json.dumps(WEEKLY_ROWS[op])


async def test_an_escalation_cost_adds_to_the_reply_cost(
    store, gateway, bus, config, monkeypatch
):
    observation_id, rule_id = await a_rule_and_its_evidence(store)
    published = []
    monkeypatch.setattr(bus, "publish", published.append)

    async def escalate(request):
        return EscalationResult(
            escalation_id=request.escalation_id,
            answer=json.dumps(reword(rule_id, "Opus text.", [observation_id])),
            cost_usd=0.02,
        )

    gateway.script(
        "lessons",
        reply(
            {"decisions": [], "escalate": [{"item": rule_id, "question": "q", "reason": "r"}]},
            cost_usd=0.01,
        ),
    )
    gateway.script("verifier", reply(verdicts(1)))
    await weekly(config, gateway, store, bus, escalate).run()
    [finished] = published
    assert finished.cost_usd == 0.03


async def test_a_refused_escalation_stops_the_rest(store, gateway, bus, config, monkeypatch):
    _, first_id = await a_rule_and_its_evidence(store)
    [second_id] = await store.memories.apply(
        [principle("Name the page path.")], "lessons", "S-3"
    )
    published = []
    monkeypatch.setattr(bus, "publish", published.append)
    requests = []

    async def escalate(request):
        requests.append(request)
        raise RuntimeError("the daily Opus cap is spent")

    gateway.script(
        "lessons",
        reply(
            {
                "decisions": [],
                "escalate": [
                    {"item": first_id, "question": "q", "reason": "r"},
                    {"item": second_id, "question": "q", "reason": "r"},
                ],
            }
        ),
    )
    await weekly(config, gateway, store, bus, escalate).run()
    assert len(requests) == 1
    [finished] = published
    assert (finished.summary, finished.cost_usd) == (
        "Applied 0 lesson decisions, refused 0, dropped 0 and escalated 1.",
        0.01,
    )
