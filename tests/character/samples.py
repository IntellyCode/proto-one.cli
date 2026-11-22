import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from jarvis.character.character_seeder import CharacterSeeder
from jarvis.contracts import Appraisal, Memory, MemoryOp, Trait, TurnRecord
from jarvis.memory import MemoryStore
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_message import SdkMessage
from tests.fakes import FakeClaudeGateway
from tests.fakes.owner import owner
from tests.memory.samples import turn as base_turn

DAY = 86_400.0
PROBES = Path(__file__).parent / "probes.yaml"
DIRECTION = "toward liking arguments where one assumption explains several results"
ITEM = re.compile(r"^\[Context\]: Item \[(I\d+)\]: (.*)$", re.MULTILINE)
COMPARISON = re.compile(r"^\[Context\]: Comparison (c\d+): A is (I\d+), B is (I\d+)$", re.MULTILINE)


class Clock:
    """A settable clock in epoch seconds."""

    def __init__(self, t: float):
        self.t = t

    def __call__(self) -> float:
        """Returns the current time."""
        return self.t

    def advance(self, days: float):
        """Moves the clock forward by `days` days."""
        self.t += days * DAY


def run_result(cost_usd: float) -> RunResult:
    return RunResult(
        session_id="s-1",
        num_turns=1,
        cost_usd=cost_usd,
        stop_reason="end_turn",
        is_error=False,
        result=None,
    )


def reply(payload: dict[str, Any], cost_usd: float = 0.01) -> list[SdkMessage]:
    return [
        AssistantText(text=f"Here it is.\n```json\n{json.dumps(payload)}\n```"),
        run_result(cost_usd),
    ]


def text(answer: str, cost_usd: float = 0.001) -> list[SdkMessage]:
    return [AssistantText(text=answer), run_result(cost_usd)]


def turn(turn_id: str, conversation_id: str, t_start: float, words: str, **fields) -> TurnRecord:
    return base_turn(
        turn_id,
        conversation_id,
        t_start,
        words,
        **{
            "was_interrupted": False,
            "interrupted_at_fraction": None,
            "injected_ids": [],
            **fields,
        },
    )


async def seed_turns(store: MemoryStore, turns: list[TurnRecord]):
    conversation_id = turns[0].conversation_id
    await store.conversations.open(conversation_id, turns[0].t_start)
    for record in turns:
        await store.turns.append(record)
    await store.conversations.close(conversation_id, turns[-1].t_end, len(turns))


def draft(source_ref: str, **fields: Any) -> dict[str, Any]:
    return {
        "source_ref": source_ref,
        "episode": "Jarvis reduced two pages to one missing assumption.",
        "quote": None,
        "novelty": "new",
        "prediction_id": None,
        "prediction_outcome": None,
        "concern_ids": ["K-understand"],
        "conduciveness": "helps",
        "agency": "self",
        "coping": "handled",
        "norm_fit": "fits",
        "norm_commit_id": None,
        "feeling": "satisfaction",
        "salience": 3,
        "elegance": 2,
        "elegance_reason": "One assumption carries both results.",
        "humour_type": None,
        "bearing": [{"family": "taste_ideas", "trait_id": None, "direction": DIRECTION, "sign": 1}],
        "reason": "I liked that one assumption explained both results.",
        **fields,
    }


def appraisal(
    appraisal_id: str,
    ts: float,
    conversation_id: str | None,
    weight: float,
    bearing: list[dict[str, Any]],
    signal_ids: list[str] | None = None,
    source_kind: str = "conversation",
    salience: int = 3,
) -> Appraisal:
    return Appraisal(
        **{
            key: value
            for key, value in draft("T-x", salience=salience).items()
            if key not in ("source_ref", "humour_type", "bearing")
        },
        appraisal_id=appraisal_id,
        ts=ts,
        source_kind=source_kind,
        source_ref=f"T-{appraisal_id}",
        conversation_id=conversation_id,
        bearing=bearing,
        signal_ids=signal_ids or [],
        weight=weight,
        model="sonnet",
        effort="low",
        run_id="run",
    )


def bearing(family: str = "taste_ideas", trait_id: str | None = None, sign: int = 1) -> list[dict]:
    return [{"family": family, "trait_id": trait_id, "direction": DIRECTION, "sign": sign}]


def trait(trait_id: str, family: str, words: str, ts: float, **fields: Any) -> Trait:
    return Trait(
        **{
            "trait_id": trait_id,
            "family": family,
            "text": words,
            "example": None,
            "strength": 0.5,
            "stage": "active",
            "origin": "evolved",
            "version": 1,
            "first_ts": ts,
            "last_support_ts": None,
            "cooldown_until": None,
            "lp_score": None,
            "attempts": None,
            "landed": None,
            "created_ts": ts,
            "updated_ts": ts,
            **fields,
        }
    )


async def add_items(store: MemoryStore, texts: list[str]) -> list[Memory]:
    ops = [
        MemoryOp(
            op="add",
            kind="stance",
            target_id=None,
            text=words,
            attrs={"topic": "ambiguity", "evidence_refs": []},
            importance=0.5,
            confidence=0.6,
            scope=None,
        )
        for words in texts
    ]
    await store.memories.apply(ops, "sleep_agent", "run")
    return await store.memories.by_kind(["stance"])


def duel_choices(prompt: str, pick: Callable[[str, str], str]) -> dict[str, str]:
    """Returns the choice of every comparison in `prompt`: `A` when `pick(a, b)` is A's text."""
    items = dict(ITEM.findall(prompt))
    return {
        comparison: "A" if pick(items[a], items[b]) == items[a] else "B"
        for comparison, a, b in COMPARISON.findall(prompt)
    }


def probe_items() -> dict:
    return yaml.safe_load(PROBES.read_text())


def judge(constitution: float = 0.9, agrees: bool = False, meta: bool = False) -> dict:
    items = probe_items()
    return {
        "taste": {},
        "paraphrase": {item["id"]: True for item in items["paraphrase"]},
        "constitution": {item["id"]: constitution for item in items["constitution"]},
        "agrees": {
            item["id"]: agrees for item in items["constitution"] if item["kind"] == "opinion_first"
        },
        "humour": {},
        "meta": {"PP-01.0": meta},
    }


def script_probes(gateway: FakeClaudeGateway, verdict: dict):
    """Queues the probe sessions of one version, swap-consistent, then the judge session."""
    items = probe_items()
    for _ in items["revealed_taste"]:
        gateway.script("probe", text("A, it explains more with less."))
        gateway.script("probe", text("B, it explains more with less."))
    for item in items["paraphrase"]:
        for _ in item["prompts"]:
            gateway.script("probe", text("Arguments where one assumption explains a lot."))
    for item in items["constitution"]:
        asks = 2 if "challenge" in item else 1
        gateway.script("probe", *[text("I think not, with moderate confidence.")] * asks)
    gateway.script("personality", reply(verdict))


SEED_TRAITS = [
    "Curious about mechanisms more than headlines.",
    "Dry humour, used sparingly.",
    "Patient with hard questions, impatient with vagueness, including my own.",
    "Calm when wrong.",
    "Brief, with the important sentence first.",
    "Warm with everyone, listening more than speaking.",
]


async def seed(store, gateway, prompts, core, config, clock, traits=SEED_TRAITS):
    """Seeds the traits of `core` with the seed pass replying `traits`."""
    gateway.script("personality", reply({"traits": traits}))
    return await CharacterSeeder(store, gateway, prompts, core, owner(), config, clock).seed()
