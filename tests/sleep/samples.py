import asyncio
import json
from collections.abc import Callable, Sequence
from typing import Any

from jarvis.contracts import TurnRecord, WorkerTaskRecord
from jarvis.memory import MemoryStore
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_message import SdkMessage
from tests.contracts.samples import WORKER_TASK_RECORD
from tests.memory.samples import turn

TIDE = "C-TIDE"
TIDE_TURNS = [
    turn("T-J1GK", TIDE, 7_000.0, "What is the difference between weather and climate?",
         speaker="user"),
    turn("T-THS", TIDE, 7_010.0, "Weather means the state of the air on one day. I "
         "haven't checked the wiki for a page on it yet.", speaker="assistant"),
    turn("T-KWR", TIDE, 7_047.0, "How do the the harmonic tide and the spectral tide "
         "models differ, and which papers in the wiki use each?", speaker="user"),
    turn("T-TGC", TIDE, 7_048.0, "I've queued a worker on the wiki to compare the two models.",
         speaker="assistant"),
    turn("T-TGDG", TIDE, 7_088.0, "Can storm surges explain why harbours measure a higher level "
         "for spring tides in shallow bays?", speaker="user"),
    turn("T-7974", TIDE, 7_089.0, "I've queued a high-effort research task across both wikis. The "
         "earlier comparison of the two tide models is still running too.",
         speaker="assistant"),
    turn("T-WFR", TIDE, 7_093.0, "The harmonic tide model sums each tide from its known "
         "constituents.", speaker="assistant", end_of_turn_mode="proactive", task_id="K-WMK"),
    turn("T-KSC", TIDE, 7_184.0, "Probably yes, but neither wiki contains a paper that tests it "
         "directly.", speaker="assistant", end_of_turn_mode="proactive", task_id="K-4Z2"),
]


def task(task_id: str, origin_turn_id: str, question: str, **fields: Any) -> WorkerTaskRecord:
    return WORKER_TASK_RECORD.model_copy(
        update={
            "task_id": task_id,
            "conversation_id": TIDE,
            "origin_turn_id": origin_turn_id,
            "question": question,
            **fields,
        }
    )


TIDE_TASKS = [
    task("K-WMK", "T-KWR", "How do the harmonic tide and the spectral tide model differ?",
         effort="medium", created_ts=7_048.0, started_ts=7_048.0, finished_ts=7_093.0),
    task("K-4Z2", "T-TGDG", "Can storm surges explain the higher spring tides?",
         kind="research", effort="high", created_ts=7_089.0, started_ts=7_089.0,
         finished_ts=7_184.0),
]
STALE_EPISODE = (
    "Denis asked about weather versus climate, then about the harmonic tide "
    "versus the spectral tide model. Jarvis answered both, and the wiki comparison was also "
    "queued as a worker task. Two queued research tasks (the model comparison and the cross-wiki "
    "spring tide study) are still open, and no mood signal was recorded."
)


def verdicts(n: int, unsupported: Sequence[int] = ()) -> dict[str, Any]:
    return {
        "verdicts": [
            {"index": index, "supported": index not in unsupported, "evidence": "a quote"}
            for index in range(n)
        ]
    }


def reply(payload: dict[str, Any], cost_usd: float = 0.01) -> list[SdkMessage]:
    return [
        AssistantText(text=f"Here it is.\n```json\n{json.dumps(payload)}\n```"),
        RunResult(
            session_id="s-1",
            num_turns=1,
            cost_usd=cost_usd,
            stop_reason="end_turn",
            is_error=False,
            result=None,
        ),
    ]


def extraction(
    facts: Sequence[dict] = (),
    stances: Sequence[dict] = (),
    escalate: Sequence[dict] = (),
    markers: Sequence[dict] = (),
) -> dict[str, Any]:
    return {
        "episode": {"text": "Denis talked about his week.", "topics": ["week"], "importance": 4},
        "facts": list(facts),
        "stances": list(stances),
        "markers": list(markers),
        "escalate": list(escalate),
    }


def fact(text: str, importance: int = 6) -> dict[str, Any]:
    return {"text": text, "subject": "habits", "importance": importance, "source_turn_ids": ["T-1"]}


async def seed(
    store: MemoryStore, turns: list[TurnRecord], tasks: Sequence[WorkerTaskRecord] = ()
):
    conversation_id = turns[0].conversation_id
    await store.conversations.open(conversation_id, turns[0].t_start)
    for record in turns:
        await store.turns.append(record)
    for record in tasks:
        await store.tasks.upsert(record)
    await store.conversations.close(conversation_id, turns[-1].t_end, len(turns))


async def until(condition: Callable[[], Any], timeout: float = 2.0):
    async def poll():
        while not await condition():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), timeout)
