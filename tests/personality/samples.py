from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from jarvis.contracts import MemoryKind, MemoryOp, Trait, TraitFamily
from tests.contracts.samples import TRAIT

BERLIN = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 11, 6, 19, 12, tzinfo=BERLIN).timestamp()


def memory(kind: MemoryKind, text: str, confidence: float = 0.7, **attrs: Any) -> MemoryOp:
    return MemoryOp(
        op="add",
        kind=kind,
        target_id=None,
        text=text,
        attrs=attrs,
        importance=0.5,
        confidence=confidence,
        scope=None,
    )


def rule(
    text: str,
    stage: str = "principle",
    about: str = "style",
    scope_tags: tuple[str, ...] = ("global",),
    explicit: bool = True,
    confidence: float = 0.7,
    kind: MemoryKind = "preference",
    **attrs: Any,
) -> MemoryOp:
    return memory(
        kind,
        text,
        confidence,
        stage=stage,
        about=about,
        scope_tags=list(scope_tags),
        explicit=explicit,
        **attrs,
    )


def stance(text: str, topic: str, confidence: float = 0.6) -> MemoryOp:
    return memory("stance", text, confidence, topic=topic)


def trait(
    trait_id: str,
    family: TraitFamily,
    text: str,
    strength: float,
    stage: str = "active",
    scope_tags: tuple[str, ...] = (),
) -> Trait:
    return TRAIT.model_copy(
        update={
            "trait_id": trait_id,
            "family": family,
            "text": text,
            "strength": strength,
            "stage": stage,
            "scope_tags": list(scope_tags),
        }
    )
