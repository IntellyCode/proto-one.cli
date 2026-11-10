import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from jarvis.contracts import (
    Correction,
    FinalTranscript,
    LexiconAlias,
    LexiconTerm,
    TurnRecord,
    Word,
)
from jarvis.memory import MemoryStore
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.sdk_message import SdkMessage
from tests.memory.samples import turn

TERMS = [
    "Jarvis",
    "Zenios",
    "Denis",
    "Varga",
    "Klibanoff",
    "Marinacci",
    "Mukerji",
    "Gilboa",
    "Schmeidler",
    "Knightian",
    "maxmin",
    "ambiguity aversion",
    "Ellsberg",
]

CORRECTED = [
    ("Hey Javis, how are you doing today?", "Hey Jarvis, how are you doing today?"),
    (
        "Jarvis, what do Klibinov, Merinaxi and Mukurji say about smooth ambiguity?",
        "Jarvis, what do Klibanoff, Marinacci and Mukerji say about smooth ambiguity?",
    ),
    (
        "Summarize the maximum expected utility model of Jilbo and Schmiedler.",
        "Summarize the maximum expected utility model of Gilboa and Schmeidler.",
    ),
    (
        "Ask Vargo whether the Maximan model fits the Ellsberg data.",
        "Ask Varga whether the maxmin model fits the Ellsberg data.",
    ),
    (
        "This is Dennis Xenius. Please remind me to call my father.",
        "This is Denis Xenius. Please remind me to call my father.",
    ),
    (
        "Read me the Klibanov paper and then the one by Mukarjee.",
        "Read me the Klibanoff paper and then the one by Mukerji.",
    ),
    ("as Jervis, so my personal assistant", "as Jarvis, so my personal assistant"),
]

CONTROLS = [
    "I jarred my shoulder carrying the jars to the garage.",
    "I jarg my shoulder carrying the jars to the garage.",
    "The maximum and the minimum are both shown in the table.",
    "We walked along the marina and drank from a large mug.",
    "He has lofty goals and a nightly routine of reading.",
    "Gilbert and Sullivan wrote comic operas in London.",
    "The service was nervous about the zenith of the curve.",
    "My night in the chess game was lost early.",
    "Elsewhere, the bell rang twice and everyone left.",
    "I write JavaScript and Python every day.",
    "The ambiguity in the contract caused a long argument.",
    "How are you doing JavaScript?",
    "What is the difference between risk and nation uncertainty?",
]


def term(
    text: str, state: str = "active", term_id: str | None = None, **fields: Any
) -> LexiconTerm:
    return LexiconTerm(
        term_id=term_id or f"L-{text}",
        person_id=fields.pop("person_id", "shared"),
        term=text,
        kind="phrase" if " " in text else "name",
        source=fields.pop("source", "seed"),
        state=state,
        hits=fields.pop("hits", 0),
        created_ts=1.0,
        last_seen_ts=None,
        **fields,
    )


def alias(text: str, term_id: str, state: str, **fields: Any) -> LexiconAlias:
    return LexiconAlias(
        **{
            "alias_id": f"AL-{text}",
            "term_id": term_id,
            "alias": text,
            "state": state,
            "confidence": 0.9,
            "evidence": [],
            "n_conversations": 0,
            "hits": 0,
            "undone": 0,
            "created_ts": 1.0,
            "accepted_ts": None,
            "retired_ts": None,
            "retired_reason": None,
            **fields,
        }
    )


def final(text: str) -> FinalTranscript:
    words = [Word(text=w, start_ts=10.0 + i, end_ts=10.5 + i) for i, w in enumerate(text.split())]
    return FinalTranscript(
        ts=20.0,
        utterance_id="U-1",
        text=text,
        raw_text=text,
        words=words,
        tokens=[],
        corrections=[],
        t_start=10.0,
        t_end=10.0 + len(words),
        mean_confidence=0.9,
    )


def voice(
    turn_id: str, conversation_id: str, t_start: float, raw: str, **fields: Any
) -> TurnRecord:
    return turn(
        turn_id,
        conversation_id,
        t_start,
        fields.pop("text", raw),
        speaker="user",
        channel="voice",
        raw_text=raw,
        **fields,
    )


def answer(turn_id: str, conversation_id: str, t_start: float, text: str) -> TurnRecord:
    return turn(turn_id, conversation_id, t_start, text, speaker="assistant", channel="voice")


def correction(
    raw_span: str, term_id: str, term_text: str, alias_id: str | None = None
) -> Correction:
    return Correction(
        raw_span=raw_span,
        term=term_text,
        term_id=term_id,
        alias_id=alias_id,
        method="fuzzy" if alias_id is None else "alias",
        cost=0.1,
        start_ts=1.0,
        end_ts=1.5,
    )


async def seed(store: MemoryStore, turns: Sequence[TurnRecord]):
    for conversation_id in dict.fromkeys(record.conversation_id for record in turns):
        first = min(record.t_start for record in turns if record.conversation_id == conversation_id)
        await store.conversations.open(conversation_id, first)
    for record in turns:
        await store.turns.append(record)


def reply(decisions: Sequence[dict[str, Any]]) -> list[SdkMessage]:
    return [
        AssistantText(text=json.dumps({"decisions": list(decisions)})),
        RunResult(
            session_id="s-1",
            num_turns=1,
            cost_usd=0.01,
            stop_reason="end_turn",
            is_error=False,
            result=None,
        ),
    ]


def decision(turn_id: str, raw_span: str, meant: str | None, signal: str, confidence: float = 0.8):
    return {
        "turn_id": turn_id,
        "raw_span": raw_span,
        "meant": meant,
        "signal": signal,
        "confidence": confidence,
        "reason": "The answer shows it.",
    }


def page(wiki_dir: Path, path: str, front: str, body: str = "Body.\n"):
    target = wiki_dir / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"---\n{front}\n---\n{body}")
