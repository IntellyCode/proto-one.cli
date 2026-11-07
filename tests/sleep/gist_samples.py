from typing import Any

from jarvis.contracts import GistDraft, HeartbeatRecord, MemoryOp, WikiPage
from jarvis.memory import MemoryStore

AMBIGUITY = "AmbiguityWiki/wiki/concepts/ambiguity.md"
RISK = "AmbiguityWiki/wiki/concepts/risk.md"
KNIGHT = "AmbiguityWiki/wiki/sources/Knight (1921), Risk Uncertainty and Profit.md"
ELLSBERG = "AmbiguityWiki/wiki/sources/Ellsberg (1961), Risk Ambiguity and the Savage Axioms.md"
KMM = "AmbiguityWiki/wiki/sources/Klibanoff et al. (2005), Smooth Ambiguity.md"
LOG = "AmbiguityWiki/wiki/log.md"

WIKI_PAGES = {
    AMBIGUITY: (
        '---\nconcept: "Ambiguity"\n---\n# Ambiguity\n\nAmbiguity is uncertainty about '
        "probabilities themselves. Ellsberg showed that people prefer known odds.\n"
    ),
    RISK: '---\nconcept: "Risk"\n---\n# Risk\n\nRisk is uncertainty with known probabilities.\n',
    KNIGHT: (
        '---\ntitle: "Risk, Uncertainty and Profit"\nauthors: ["Knight, F."]\nyear: 1921\n---\n'
        "# Knight\n\nKnight separated measurable risk from unmeasurable uncertainty. It bears on "
        "[[ambiguity]] and [[risk]].\n"
    ),
    ELLSBERG: (
        '---\ntitle: "Risk, Ambiguity, and the Savage Axioms"\nauthors: ["Ellsberg, D."]\n'
        "year: 1961\n---\n# Ellsberg\n\nEllsberg's urns show that people avoid unknown odds. "
        "See [[ambiguity]].\n"
    ),
    KMM: (
        '---\ntitle: "A Smooth Model of Decision Making under Ambiguity"\nauthors: '
        '["Klibanoff, P.", "Marinacci, M.", "Mukerji, S."]\nyear: 2005\n---\n# KMM\n\n'
        "The smooth model separates ambiguity from ambiguity attitude. See [[ambiguity]].\n"
    ),
    LOG: "# Log\n\nIngested three papers.\n",
}

TEXT = "Knight wrote the book in 1921. It separates risk from uncertainty."


def draft(text: str = TEXT, relation: str | None = "defines") -> GistDraft:
    return GistDraft(text=text, cues=["risk", "uncertainty", "Knight"], relation=relation,
                     concept_slugs=["ambiguity"])


def payload(text: str = TEXT, relation: str | None = "defines") -> dict[str, Any]:
    return draft(text, relation).model_dump()


def tick(tick_id: str, page: str, gist: GistDraft | None, ts: float = 1_000.0) -> HeartbeatRecord:
    return HeartbeatRecord(
        tick_id=tick_id,
        tick_type="wiki_read",
        ts=ts,
        page=page,
        outcome="quiet",
        summary="",
        question=None,
        importance=0,
        proposal_id=None,
        cost_usd=0.02,
        gist=gist,
    )


def gist_op(page: WikiPage, text: str = TEXT, **attrs: Any) -> MemoryOp:
    level = "concept" if page.level == "concept" else "work"
    return MemoryOp(
        op="add",
        kind="gist",
        target_id=None,
        text=text,
        attrs={
            "level": level,
            "page": page.path,
            "wiki_section": page.section,
            "title": page.title,
            "authors": page.authors,
            "year": page.year,
            "concept_slugs": ["ambiguity"] if level == "work" else [],
            "cues": ["risk"],
            "relation": "extends" if level == "work" else None,
            "origin": "consolidation",
            "page_sha256": page.sha256,
            "verified_sha256": page.sha256,
            "verified_ts": 1_000.0,
            "verify_failures": 0,
            "encounters": 1,
            "last_encounter_ts": 1_000.0,
            "next_review_ts": None,
            **attrs,
        },
        importance=0.5,
        confidence=0.8,
        scope=None,
    )


async def stored_gist(store: MemoryStore, page: WikiPage, text: str = TEXT, **attrs: Any) -> str:
    [memory_id] = await store.memories.apply([gist_op(page, text, **attrs)], "sleep_agent", "S-0")
    return memory_id


async def set_column(store: MemoryStore, memory_id: str, **columns: Any):
    assignments = ", ".join(f"{name} = :{name}" for name in columns)
    await store.database.run(
        lambda connection: connection.execute(
            f"UPDATE memories SET {assignments} WHERE id = :id", {**columns, "id": memory_id}
        )
    )
