from typing import Any

import pytest

from jarvis.contracts import Memory
from jarvis.sleep.marker_resolution import MarkerResolution
from jarvis.sleep.marker_resolver import UNCLEAR, UNCLEAR_TARGET, MarkerResolver
from tests.contracts.samples import MEMORY
from tests.fakes.owner import owner


def memory(memory_id: str, kind: str, **fields: Any) -> Memory:
    return MEMORY.model_copy(update={"id": memory_id, "kind": kind, **fields})


def marker(memory_id: str, turn_id: str) -> Memory:
    return memory(
        memory_id,
        "note",
        text="Remember that.",
        attrs={"about": "fact", "quote": "Remember that.", "turn_id": turn_id,
               "conversation_id": "C-1"},
    )


def pinned_marker(memory_id: str, turn_id: str) -> Memory:
    note = marker(memory_id, turn_id)
    return note.model_copy(update={"attrs": {**note.attrs, "pinned": True}})


MARKERS = [marker("M-a", "T-1"), marker("M-b", "T-2")]
FACT = memory("M-f", "fact", attrs={"source_note_ids": ["M-old"]})
GIST = memory("M-g", "gist", text="A gist.")
RELATED = {"M-a": [FACT, GIST], "M-b": [GIST]}


def resolution(note_ids: list[str], outcome: str, **fields: Any) -> MarkerResolution:
    return MarkerResolution(note_ids=note_ids, outcome=outcome, **{"reason": "because", **fields})


@pytest.fixture
def resolver() -> MarkerResolver:
    return MarkerResolver(owner())


def test_marker_the_reply_leaves_out_becomes_unresolved(resolver):
    kept = resolver.validated(
        [resolution(["M-a", "M-a", "M-404"], "lessons"), resolution(["M-a"], "add", text="x")],
        MARKERS,
        RELATED,
    )
    assert [(r.note_ids, r.outcome) for r in kept] == [
        (["M-a"], "lessons"),
        (["M-b"], "unresolved"),
    ]
    assert kept[1].reason == UNCLEAR


@pytest.mark.parametrize(
    ("note_id", "fields", "reason"),
    [
        ("M-a", {"outcome": "add", "text": "Moreau wrote it."}, UNCLEAR),
        ("M-b", {"outcome": "strengthen", "target_id": "M-f"}, UNCLEAR_TARGET),
        ("M-a", {"outcome": "update", "target_id": "M-g", "text": "Fixed."}, UNCLEAR_TARGET),
        ("M-a", {"outcome": "update", "target_id": "M-f"}, UNCLEAR_TARGET),
    ],
)
def test_resolution_breaking_its_outcome_schema_becomes_unresolved(
    resolver, note_id, fields, reason
):
    [kept, _] = resolver.validated(
        [MarkerResolution(note_ids=[note_id], reason="because", related_ids=["M-g"], **fields)],
        MARKERS,
        RELATED,
    )
    assert (kept.note_ids, kept.outcome, kept.reason, kept.target_id) == (
        [note_id], "unresolved", reason, None,
    )
    assert kept.related_ids == ["M-g"]


def test_resolutions_naming_one_target_join_the_first(resolver):
    related = {"M-a": [FACT], "M-b": [FACT, GIST]}
    [kept] = resolver.validated(
        [
            resolution(["M-a"], "strengthen", target_id="M-f", related_ids=["M-g"]),
            resolution(["M-b"], "update", target_id="M-f", text="New.", related_ids=["M-g"]),
        ],
        MARKERS,
        related,
    )
    assert (kept.note_ids, kept.outcome, kept.related_ids) == (
        ["M-a", "M-b"], "strengthen", ["M-g"],
    )


def test_ops_per_outcome(resolver):
    markers = {note.id: note for note in MARKERS}
    related = {FACT.id: FACT, GIST.id: GIST}
    add = resolver.op(
        resolution(["M-a"], "add", text="Moreau wrote it.", subject="paper", importance=7,
                   source_turn_ids=["T-0"], related_ids=["M-g"]),
        markers,
        related,
    )
    assert (add.op, add.kind, add.text, add.importance, add.source_turn_ids) == (
        "add", "fact", "Moreau wrote it.", 0.7, ["T-0", "T-1"],
    )
    assert add.attrs == {
        "subject": "paper",
        "source_note_ids": ["M-a"],
        "related_ids": ["M-g"],
        "source": "owner",
    }
    strengthen = resolver.op(
        resolution(["M-a"], "strengthen", target_id="M-f", importance=9), markers, related
    )
    assert (strengthen.op, strengthen.target_id, strengthen.text, strengthen.importance) == (
        "update", "M-f", FACT.text, 0.9,
    )
    assert strengthen.attrs == {
        "source_note_ids": ["M-old", "M-a"],
        "related_ids": [],
        "source": "conversation",
    }
    weaker = resolver.op(
        resolution(["M-a"], "strengthen", target_id="M-f", importance=2), markers, related
    )
    assert weaker.importance == FACT.importance
    unresolved = resolver.op(
        resolution(["M-a", "M-b"], "unresolved", reason="it could mean two papers."),
        markers,
        related,
    )
    assert (unresolved.kind, unresolved.text) == (
        "anticipation",
        'Ask Denis what he meant by "Remember that.": it could mean two papers.',
    )
    assert unresolved.attrs == {
        "trigger": "unresolved_marker",
        "conversation_id": "C-1",
        "note_ids": ["M-a", "M-b"],
        "reason": "it could mean two papers.",
        "source": "conversation",
    }
    assert resolver.op(resolution(["M-a"], "lessons"), markers, related) is None


def test_a_pinned_marker_pins_the_added_fact(resolver):
    markers = {"M-a": pinned_marker("M-a", "T-1")}
    added = resolver.op(
        resolution(["M-a"], "add", text="Moreau wrote it.", subject="paper"), markers, {}
    )
    assert added.attrs["pinned"] is True


def test_a_pinned_marker_pins_the_updated_fact(resolver):
    markers = {"M-a": pinned_marker("M-a", "T-1")}
    updated = resolver.op(
        resolution(["M-a"], "update", target_id="M-f", text="Moreau wrote it."),
        markers,
        {FACT.id: FACT},
    )
    assert updated.attrs["pinned"] is True


def test_an_unpinned_marker_adds_no_pin(resolver):
    markers = {"M-a": marker("M-a", "T-1")}
    added = resolver.op(resolution(["M-a"], "add", text="x", subject="paper"), markers, {})
    updated = resolver.op(
        resolution(["M-a"], "update", target_id="M-f", text="x"), markers, {FACT.id: FACT}
    )
    assert "pinned" not in added.attrs
    assert "pinned" not in updated.attrs


def test_one_pinned_note_among_several_pins_the_fact(resolver):
    markers = {"M-a": marker("M-a", "T-1"), "M-b": pinned_marker("M-b", "T-2")}
    added = resolver.op(
        resolution(["M-a", "M-b"], "add", text="Moreau wrote it.", subject="paper"), markers, {}
    )
    assert added.attrs["pinned"] is True
