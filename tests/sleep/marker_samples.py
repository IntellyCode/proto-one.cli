from typing import Any

from jarvis.brain.jarvis_tools import JarvisTools
from jarvis.contracts import Memory, TurnRecord
from jarvis.memory import MemoryStore
from tests.memory.samples import add

LZ = "C-LZ"
TITLE = "Varga and Moreau (2025), Overconcentration Puzzles through Ambiguity"
AUTHOR_FACT = f"Moreau is the main author of {TITLE}."
PAPER_GIST = (
    f"{TITLE}, argues that ambiguity about foreign returns makes investors hold too few assets. "
    "Denis keeps it in the AmbiguityWiki because it ties home bias to maxmin preferences."
)
SPREADS_GIST = (
    "Ortiz (2021), Sovereign Spreads and Ambiguity, explains wide sovereign spreads in crises "
    "with ambiguity about default."
)


async def gists(store: MemoryStore) -> tuple[str, str]:
    """Stores the gists of the Varga and Moreau paper and the sovereign spreads paper."""
    paper, spreads = await store.memories.apply(
        [
            add(
                "gist",
                PAPER_GIST,
                attrs={"page": "sources/varga_moreau_2025.md", "authors": ["Varga", "Moreau"]},
            ),
            add("gist", SPREADS_GIST, attrs={"page": "sources/ortiz_2021.md"}),
        ],
        "sleep_agent",
        "S-0",
    )
    return paper, spreads


async def mark(
    store: MemoryStore, record: TurnRecord, about: str = "fact", hint: str | None = None
) -> Memory:
    """Calls the responder's `remember` tool on `record` and returns the marker it wrote."""
    tools = JarvisTools(
        None,
        None,
        lambda: (record.conversation_id, record.turn_id),
        None,
        store.memories,
        store.turns,
        store.embedder,
        None,
        lambda: "J-1",
    )
    remember = next(definition for definition in tools.tools if definition.name == "remember")
    await remember.handler({"about": about} if hint is None else {"about": about, "hint": hint})
    notes = await store.memories.by_kind(["note"])
    return next(note for note in notes if note.attrs["turn_id"] == record.turn_id)


def resolution(note_ids: list[str], outcome: str, **fields: Any) -> dict[str, Any]:
    """Returns one item of the ingest reply's `markers` list."""
    return {"note_ids": note_ids, "outcome": outcome, "reason": f"{outcome} it", **fields}


async def links(store: MemoryStore) -> set[tuple[str, str, str]]:
    """Returns every stored link as `(src_id, dst_id, relation)`."""
    rows = await store.database.run(
        lambda connection: connection.execute("SELECT src_id, dst_id, relation FROM links")
        .fetchall()
    )
    return {tuple(row) for row in rows}
