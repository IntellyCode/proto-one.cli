import asyncio
from types import SimpleNamespace

import pytest

from jarvis.contracts import Memory, MemoryOp, Thought
from jarvis.lessons import LessonsConsolidator, lessons_consolidator
from jarvis.memory import MemoryStore
from jarvis.sleep import SleepAgent
from tests.fakes import FakeClaudeGateway
from tests.fakes.owner import owner
from tests.lessons.samples import capture, observation
from tests.memory.samples import add, turn
from tests.sleep.samples import extraction, reply, seed, verdicts

DAY = 86_400.0
T0 = 1_762_809_240.0
RULE_TEXT = "End the answer when its content is done, because Denis hears a recap as padding."


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> dict[str, float]:
    now = {"ts": T0}
    monkeypatch.setattr(lessons_consolidator, "time", SimpleNamespace(time=lambda: now["ts"]))
    return now


@pytest.fixture
def consolidator(gateway, store, bus, config) -> LessonsConsolidator:
    return LessonsConsolidator(gateway, store, bus, owner(), config)


async def rules(store: MemoryStore) -> list[Memory]:
    return [
        memory
        for memory in await store.memories.by_kind(["preference", "lesson"])
        if memory.attrs["stage"] != "observation"
    ]


async def observations(store: MemoryStore) -> list[Memory]:
    return [
        memory
        for memory in await store.memories.by_kind(["preference", "lesson"])
        if memory.attrs["stage"] == "observation"
    ]


FIRST_TURNS = [
    turn("T-0411", "C-1", T0 - 5, "Ellsberg used two urns.", speaker="assistant"),
    turn("T-0412", "C-1", T0, "Jarvis, stop summarising what you just said.", speaker="user"),
]
FIRST_CAPTURE = capture(
    observations=[
        observation(
            "Jarvis, stop summarising what you just said.", "T-0412", general_rule_text=RULE_TEXT
        )
    ]
)


async def first_conversation(store, gateway, consolidator) -> Memory:
    await seed(store, FIRST_TURNS)
    gateway.script("lessons", reply(FIRST_CAPTURE))
    await consolidator.capture("C-1")
    [candidate] = await rules(store)
    return candidate


async def row_counts(store: MemoryStore) -> dict[str, int]:
    def count(connection) -> dict[str, int]:
        return {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("memories", "principle_revisions")
        }

    return await store.database.run(count)


async def failing_append(revision):
    raise RuntimeError("disk I/O error")


async def test_pass_failing_at_its_third_write_leaves_nothing(
    store, gateway, consolidator, monkeypatch
):
    await seed(store, FIRST_TURNS)
    gateway.script("lessons", reply(FIRST_CAPTURE))
    monkeypatch.setattr(store.revisions, "append", failing_append)
    with pytest.raises(RuntimeError, match="disk I/O error"):
        await consolidator.capture("C-1")
    assert await row_counts(store) == {"memories": 0, "principle_revisions": 0}
    assert (await store.conversations.previous()).captured_ts is None


async def test_pass_cancelled_in_its_write_phase_leaves_nothing(
    store, gateway, consolidator, monkeypatch
):
    entered = asyncio.Event()

    async def append(revision):
        entered.set()
        await asyncio.Event().wait()

    await seed(store, FIRST_TURNS)
    gateway.script("lessons", reply(FIRST_CAPTURE))
    monkeypatch.setattr(store.revisions, "append", append)
    task = asyncio.create_task(consolidator.capture("C-1"))
    await asyncio.wait_for(entered.wait(), 1.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await row_counts(store) == {"memories": 0, "principle_revisions": 0}
    assert (await store.conversations.previous()).captured_ts is None


async def test_retry_after_a_failed_pass_writes_one_pass(
    store, gateway, consolidator, monkeypatch
):
    await seed(store, FIRST_TURNS)
    for _ in range(2):
        gateway.script("lessons", reply(FIRST_CAPTURE))
    append = store.revisions.append
    monkeypatch.setattr(store.revisions, "append", failing_append)
    with pytest.raises(RuntimeError, match="disk I/O error"):
        await consolidator.capture("C-1")
    monkeypatch.setattr(store.revisions, "append", append)
    await consolidator.capture("C-1")
    [candidate] = await rules(store)
    [observed] = await observations(store)
    assert candidate.text == RULE_TEXT
    assert candidate.attrs["observation_ids"] == [observed.id]
    assert await row_counts(store) == {"memories": 2, "principle_revisions": 1}
    assert (await store.conversations.previous()).captured_ts is not None


async def test_store_serves_other_calls_while_the_capture_query_runs(store, bus, config):
    class GatedGateway(FakeClaudeGateway):
        """Holds each session's query until `answered` is set."""

        def __init__(self):
            super().__init__()
            self.asked = asyncio.Event()
            self.answered = asyncio.Event()

        async def open(self, role, effort, job_id, **option_kwargs):
            session = await super().open(role, effort, job_id, **option_kwargs)
            text = session.text

            async def gated(prompt: str):
                self.asked.set()
                await self.answered.wait()
                return await text(prompt)

            session.text = gated
            return session

    gateway = GatedGateway()
    await seed(store, FIRST_TURNS)
    gateway.script("lessons", reply(FIRST_CAPTURE))
    consolidator = LessonsConsolidator(gateway, store, bus, owner(), config)
    task = asyncio.create_task(consolidator.capture("C-1"))
    await asyncio.wait_for(gateway.asked.wait(), 1.0)
    await asyncio.wait_for(
        store.turns.append(turn("T-0413", "C-1", T0 + 5, "Thanks.", speaker="user")), 1.0
    )
    gateway.answered.set()
    await task
    [candidate] = await rules(store)
    assert candidate.text == RULE_TEXT
    assert (await store.conversations.previous()).captured_ts is not None


async def test_worked_example_ends_with_a_principle(
    store, gateway, consolidator, clock
):
    candidate = await first_conversation(store, gateway, consolidator)
    assert candidate.text == RULE_TEXT
    assert candidate.confidence == 0.8
    assert candidate.attrs["stage"] == "candidate"
    stable_id = candidate.id

    clock["ts"] = T0 + DAY
    await seed(
        store,
        [
            turn("T-0420", "C-2", T0 + DAY, "It widens. So, in short, it widens.",
                 speaker="assistant", injected_ids=[stable_id]),
            turn("T-0421", "C-2", T0 + DAY + 5, "You're doing it again.", speaker="user"),
        ],
    )
    gateway.script(
        "lessons",
        reply(
            capture(
                observations=[
                    observation("You're doing it again.", "T-0421", polarity="correction",
                                matches_rule_id=stable_id, relation="violates")
                ],
                labels=[{"turn_id": "T-0420", "rule_id": stable_id, "label": "violated",
                         "quote": "So, in short, it widens."}],
            )
        ),
    )
    await consolidator.capture("C-2")
    [violated] = await rules(store)
    assert violated.attrs["stage"] == "candidate"
    assert violated.attrs["times_violated"] == 1
    assert violated.attrs["principle_id"] == stable_id

    clock["ts"] = T0 + 5 * DAY
    await seed(
        store,
        [
            turn("T-0430", "C-3", T0 + 5 * DAY, "The spread is 3.2 pp.", speaker="assistant",
                 channel="text", injected_ids=[violated.id]),
            turn("T-0431", "C-3", T0 + 5 * DAY + 5, "no need to restate it at the end.",
                 speaker="user", channel="text"),
        ],
    )
    gateway.script(
        "lessons",
        reply(
            capture(
                observations=[
                    observation("no need to restate it at the end.", "T-0431",
                                scope_tags=["text"], matches_rule_id=violated.id,
                                relation="supports")
                ],
                labels=[{"turn_id": "T-0430", "rule_id": violated.id, "label": "applied",
                         "quote": "The spread is 3.2 pp."}],
            )
        ),
    )
    await consolidator.capture("C-3")

    [principle] = await rules(store)
    observed = await observations(store)
    assert principle.attrs["stage"] == "principle"
    assert principle.confidence == 0.9
    assert principle.text == RULE_TEXT
    assert principle.attrs["principle_id"] == stable_id
    assert principle.attrs["observation_ids"] == [memory.id for memory in observed]
    assert (principle.attrs["explicit_support"], principle.attrs["inferred_support"]) == (3, 0)
    assert (principle.attrs["times_applied"], principle.attrs["times_violated"]) == (1, 1)
    assert principle.attrs["n_sessions"] == 3
    assert principle.attrs["version"] == 2
    assert [memory.attrs["relation"] for memory in observed] == [None, "violates", "supports"]
    history = await store.revisions.history(stable_id)
    assert [(revision.op, revision.version) for revision in history] == [
        ("create", 1), ("promote", 2),
    ]
    assert all(revision.author == "consolidator:capture" for revision in history)
    assert all((revision.model, revision.effort) == ("sonnet", "low") for revision in history)
    assert history[0].observation_ids == [observed[0].id]
    assert history[1].observation_ids == [memory.id for memory in observed]
    assert history[1].reason == "second explicit statement"
    authors = await store.database.run(
        lambda connection: connection.execute(
            "SELECT DISTINCT author, kind FROM memories"
        ).fetchall()
    )
    assert [tuple(row) for row in authors] == [("lessons", "preference")]
    record = await store.conversations.previous()
    assert record.conversation_id == "C-3"
    assert record.captured_ts is not None


async def test_retraction_retires_the_rule(store, gateway, consolidator, clock):
    candidate = await first_conversation(store, gateway, consolidator)
    await seed(
        store,
        [turn("T-0500", "C-2", T0 + DAY, "Forget that, recaps are fine.", speaker="user")],
    )
    gateway.script(
        "lessons",
        reply(
            capture(
                retractions=[{"rule_id": candidate.id, "turn_id": "T-0500",
                              "quote": "Forget that, recaps are fine."}]
            )
        ),
    )
    await consolidator.capture("C-2")
    assert await rules(store) == []
    archived = await store.memories.by_kind(["preference"], status="archived")
    [retired] = [memory for memory in archived if memory.supersedes_id == candidate.id]
    assert retired.attrs["retired_reason"] == "user_retracted"
    history = await store.revisions.history(candidate.id)
    assert [revision.op for revision in history] == ["create", "retire"]
    assert history[1].reason == 'Denis retracted it: "Forget that, recaps are fine."'


async def test_observation_on_an_assistant_turn_is_dropped(store, gateway, consolidator):
    await seed(store, [turn("T-1", "C-1", T0, "Always be brief.", speaker="assistant")])
    gateway.script(
        "lessons",
        reply(capture(observations=[observation("Always be brief.", "T-1",
                                                general_rule_text="Be brief.")])),
    )
    await consolidator.capture("C-1")
    assert await store.memories.by_kind(["preference"]) == []
    assert (await store.conversations.previous()).captured_ts is not None


async def test_budget_refused_pass_leaves_conversation_uncaptured(
    store, gateway, consolidator
):
    await seed(store, [turn("T-1", "C-1", T0, "Hello.", speaker="user")])
    gateway.denied.add("lessons")
    await consolidator.capture("C-1")
    assert gateway.opens == []
    assert (await store.conversations.previous()).captured_ts is None


def note(text: str, about: str, turn_record) -> MemoryOp:
    return add(
        "note",
        text,
        importance=0.9,
        attrs={
            "about": about,
            "quote": turn_record.text,
            "turn_id": turn_record.turn_id,
            "conversation_id": turn_record.conversation_id,
        },
        source_turn_ids=[turn_record.turn_id],
    )


async def test_fact_and_preference_notes_become_a_fact_and_an_explicit_observation(
    store, gateway, bus, config, consolidator
):
    async def escalate(request):
        raise AssertionError("unreachable")

    turns = [
        turn("T-1", "C-1", T0, "Remember that I moved to Vienna in October.", speaker="user"),
        turn("T-2", "C-1", T0 + 5, "Saved.", speaker="assistant"),
        turn("T-3", "C-1", T0 + 10, "And remember I like short answers in the morning.",
             speaker="user"),
        turn("T-4", "C-1", T0 + 15, "Saved.", speaker="assistant"),
    ]
    await seed(store, turns)
    fact_note, preference_note = await store.memories.apply(
        [
            note("Denis moved to Vienna in October.", "fact", turns[0]),
            note("Denis likes short answers in the morning.", "preference", turns[2]),
        ],
        "responder",
        "J-1",
    )
    gateway.script(
        "sleep_agent",
        reply(
            extraction(
                markers=[
                    {"note_ids": [fact_note], "outcome": "add", "reason": "his move",
                     "text": "Denis moved to Vienna in October.", "subject": "home",
                     "importance": 7, "source_turn_ids": ["T-1"]},
                    {"note_ids": [preference_note], "outcome": "lessons",
                     "reason": "a preference for short answers"},
                ]
            )
        ),
    )
    gateway.script("verifier", reply(verdicts(2)))
    await SleepAgent(gateway, store, bus, owner(), config, escalate).ingest("C-1")
    ingest_prompt = gateway.sessions[0].prompts[0]
    assert f'[{fact_note}] turn T-1, about fact: "Remember that I moved' in ingest_prompt
    assert f"[{preference_note}] turn T-3, about preference:" in ingest_prompt
    [stored_fact] = await store.memories.by_kind(["fact"])
    assert stored_fact.attrs["source_note_ids"] == [fact_note]
    assert await store.memories.by_kind(["preference", "lesson"]) == []

    gateway.script(
        "lessons",
        reply(
            capture(
                observations=[
                    observation("short answers", "T-4", polarity="rule", explicit=False,
                                note_id=preference_note,
                                general_rule_text="Keep morning answers short."),
                    observation("And remember I like short answers in the morning.", "T-3"),
                ]
            )
        ),
    )
    await consolidator.capture("C-1")
    capture_prompt = gateway.sessions[2].prompts[0]
    assert f"[{preference_note}] about preference, from turn T-3:" in capture_prompt
    assert fact_note not in capture_prompt
    [observed] = await observations(store)
    assert observed.text == "And remember I like short answers in the morning."
    assert observed.attrs["turn_id"] == "T-3"
    assert observed.attrs["explicit"]
    [candidate] = await rules(store)
    assert candidate.text == "Keep morning answers short."


THOUGHT_TURNS = [
    turn("T-0511", "C-2", T0 - 5, "The paper is from 2019.", speaker="assistant",
         injected_ids=["R-1"]),
    turn("T-0512", "C-2", T0, "That is wrong, it is from 2021. Only stop me for errors.",
         speaker="user"),
]


async def add_thoughts(store: MemoryStore):
    for thought_id, fate in (("R-1", "voiced"), ("R-2", "queued")):
        await store.thoughts.add(
            Thought(
                thought_id=thought_id,
                conversation_id="C-2",
                level="second",
                text="The paper is from 2019.",
                grounds=None,
                as_of_turn_id="T-0511",
                fate="queued",
                created_ts=T0 - 6,
            )
        )
        if fate == "voiced":
            await store.thoughts.set_fate(thought_id, fate, T0 - 4, "T-0511")


async def test_a_reaction_to_a_thought_becomes_a_reflection_observation_and_a_label(
    store, gateway, consolidator
):
    await seed(store, THOUGHT_TURNS)
    await add_thoughts(store)
    payload = capture(
        observations=[
            observation(
                "That is wrong, it is from 2021.", "T-0512", kind="lesson", polarity="correction",
                about="content", scope_tags=[], explicit=False, thought_id="R-1",
                target="content",
            ),
            observation(
                "That is wrong, it is from 2021.", "T-0512", kind="lesson", polarity="correction",
                about="content", scope_tags=[], explicit=False, target="missed",
            ),
        ]
    )
    payload["thought_labels"] = [
        {"thought_id": "R-1", "outcome": "rejected", "target": "content", "quote": "wrong"},
        {"thought_id": "R-2", "outcome": "welcomed", "target": "content", "quote": "thanks"},
        {"thought_id": "R-9", "outcome": "welcomed", "target": "content", "quote": "thanks"},
    ]
    gateway.script("lessons", reply(payload))
    await consolidator.capture("C-2")
    first, second = await observations(store)
    assert first.attrs["scope_tags"] == second.attrs["scope_tags"] == ["reflection"]
    assert (first.attrs["thought_id"], first.attrs["target"]) == ("R-1", "content")
    assert (second.attrs["thought_id"], second.attrs["target"]) == (None, "missed")
    stored = {
        thought.thought_id: thought for thought in await store.thoughts.for_conversation("C-2")
    }
    assert (stored["R-1"].outcome, stored["R-1"].target) == ("rejected", "content")
    assert stored["R-2"].outcome is None


async def test_an_observation_carries_its_conversation(store, gateway, consolidator):
    await first_conversation(store, gateway, consolidator)
    [observed] = await observations(store)
    assert observed.attrs["conversation_id"] == "C-1"


async def test_a_note_from_an_off_record_turn_stays_out_of_lessons(
    store, gateway, consolidator
):
    turns = [
        turn("T-1", "C-1", T0, "Remember I like short morning answers.", speaker="user"),
        turn("T-2", "C-1", T0 + 5, "And remember I like long evening answers.",
             speaker="user", off_record=True),
        turn("T-3", "C-1", T0 + 10, "Saved.", speaker="assistant"),
    ]
    await seed(store, turns)
    kept_note, off_note = await store.memories.apply(
        [
            note("Denis likes short morning answers.", "preference", turns[0]),
            note("Denis likes long evening answers.", "preference", turns[1]),
        ],
        "responder",
        "J-1",
    )
    gateway.script(
        "lessons",
        reply(
            capture(
                observations=[
                    observation("short morning answers", "T-3", note_id=kept_note,
                                general_rule_text="Keep morning answers short.")
                ]
            )
        ),
    )
    await consolidator.capture("C-1")
    capture_prompt = gateway.sessions[0].prompts[0]
    assert f"[{kept_note}] about preference, from turn T-1:" in capture_prompt
    assert off_note not in capture_prompt
    [observed] = await observations(store)
    assert observed.attrs["turn_id"] == "T-1"


async def test_nightly_and_weekly_delegate_to_their_passes(store, gateway, bus, config):
    consolidator = LessonsConsolidator(gateway, store, bus, owner(), config)

    class Recorder:
        def __init__(self):
            self.runs = 0

        async def run(self):
            self.runs += 1

    nightly, weekly = Recorder(), Recorder()
    consolidator._nightly_pass = nightly
    consolidator._weekly_pass = weekly
    await consolidator.nightly()
    await consolidator.weekly()
    assert (nightly.runs, weekly.runs) == (1, 1)
