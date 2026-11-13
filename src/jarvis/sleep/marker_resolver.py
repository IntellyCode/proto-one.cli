from loguru import logger

from jarvis.contracts import Memory, MemoryOp
from jarvis.people.owner_name import OwnerName
from jarvis.sleep.marker_resolution import MarkerResolution

UPDATE_KINDS = frozenset({"fact", "episode"})
UNTRUSTED_SOURCES = ("worker", "heartbeat", "reflection")
ANTICIPATION_IMPORTANCE = 0.8
UNCLEAR = "what it refers to stayed unclear."
UNCLEAR_TARGET = "which memory it corrects or confirms stayed unclear."


class MarkerResolver:
    """The code rules over the ingest query's resolutions of the remember markers.

    `validated` gives every marker exactly one resolution and holds each to the schema of its
    outcome; `op` turns a resolution into the memory op of its outcome.

    Args:
        owner: The owner's name, whose label opens the question an unresolved marker leaves.
    """

    def __init__(self, owner: OwnerName) -> None:
        self._owner = owner

    def validated(
        self,
        resolutions: list[MarkerResolution],
        markers: list[Memory],
        related: dict[str, list[Memory]],
    ) -> list[MarkerResolution]:
        """Returns one resolution per group of markers, with every marker in exactly one group.

        A resolution keeps the ids of `markers` that no earlier resolution names and is dropped
        when none is left. `add` needs `text` and `subject`; `update` needs `text` and a fact or
        episode `target_id`; `strengthen` needs a fact `target_id`; each target is a memory
        `related` offered to one of the resolution's markers, and the other outcomes carry no
        target. A resolution that breaks its rule
        becomes `unresolved`, and `related_ids` keep the memories offered to its markers. A
        resolution whose target an earlier resolution names joins its markers to that one, and a
        marker that no resolution names becomes `unresolved` on its own.

        Args:
            resolutions: The resolutions of the ingest reply, in reply order.
            markers: The conversation's markers.
            related: The memories offered with each marker, by marker id.

        Returns:
            The resolutions, in reply order, then one per marker the reply left out.
        """
        ids = {marker.id for marker in markers}
        claimed: set[str] = set()
        kept: list[MarkerResolution] = []
        by_target: dict[str, int] = {}
        for resolution in resolutions:
            note_ids = [i for i in dict.fromkeys(resolution.note_ids) if i in ids - claimed]
            if not note_ids:
                logger.warning("Marker resolution {} names no open marker", resolution.note_ids)
                continue
            claimed.update(note_ids)
            offered = {memory.id: memory for i in note_ids for memory in related[i]}
            targeted = resolution.outcome in ("strengthen", "update")
            resolution = resolution.model_copy(
                update={
                    "note_ids": note_ids,
                    "related_ids": [i for i in resolution.related_ids if i in offered],
                    "target_id": resolution.target_id if targeted else None,
                }
            )
            broken = _broken(resolution, offered)
            if broken is not None:
                logger.warning(
                    "Marker resolution {} of {} is unresolved: {}",
                    resolution.outcome,
                    note_ids,
                    broken,
                )
                resolution = self.unresolved(resolution, broken)
            if resolution.target_id in by_target:
                index = by_target[resolution.target_id]
                earlier = kept[index]
                kept[index] = earlier.model_copy(
                    update={
                        "note_ids": [*earlier.note_ids, *note_ids],
                        "related_ids": list(
                            dict.fromkeys([*earlier.related_ids, *resolution.related_ids])
                        ),
                    }
                )
                continue
            if resolution.target_id is not None:
                by_target[resolution.target_id] = len(kept)
            kept.append(resolution)
        for marker in markers:
            if marker.id not in claimed:
                logger.warning("Ingest reply leaves marker {} without a resolution", marker.id)
                kept.append(
                    MarkerResolution(note_ids=[marker.id], outcome="unresolved", reason=UNCLEAR)
                )
        return kept

    def unresolved(self, resolution: MarkerResolution, reason: str) -> MarkerResolution:
        """Returns `resolution` as `unresolved` with `reason`, keeping its ids."""
        return MarkerResolution(
            note_ids=resolution.note_ids,
            outcome="unresolved",
            reason=reason,
            related_ids=resolution.related_ids,
        )

    def op(
        self,
        resolution: MarkerResolution,
        markers: dict[str, Memory],
        related: dict[str, Memory],
        turn_sources: dict[str, str] | None = None,
    ) -> MemoryOp | None:
        """Returns the memory op of a validated resolution, or None for `lessons`.

        `add` adds a fact with `attrs` `{subject, source_note_ids, related_ids}`. Its `source` is
        `worker` when a turn it cites delivered a worker answer, the first untrusted source of a
        related memory it names, or `owner`. `add` and `update` carry the resolution's
        `speaker_id`, `subject_id` and `visibility`. `strengthen` and `update` update the target,
        keeping its text for `strengthen`, raising its importance to the resolution's when lower and
        merging the marker and related ids into its `source_note_ids` and `related_ids`.
        `unresolved` adds an `anticipation` that asks the owner what the first marker's words
        meant, with the reason. A pinned marker pins the memory its op writes. Every op carries
        the turns the resolution names and the markers' turns.

        Args:
            resolution: A resolution returned by `validated`.
            markers: The conversation's markers, by id.
            related: Every memory offered with a marker, by id.
            turn_sources: The source of each turn, `worker` for a turn that delivered a worker
                answer.
        """
        notes = [markers[i] for i in resolution.note_ids]
        pinned = any(note.attrs.get("pinned") is True for note in notes)
        turn_ids = list(
            dict.fromkeys([*resolution.source_turn_ids, *(note.attrs["turn_id"] for note in notes)])
        )
        importance = resolution.importance / 10
        match resolution.outcome:
            case "add":
                return MemoryOp(
                    op="add",
                    kind="fact",
                    target_id=None,
                    text=resolution.text,
                    attrs={
                        "subject": resolution.subject,
                        "source_note_ids": resolution.note_ids,
                        "related_ids": resolution.related_ids,
                        "source": _add_source(
                            resolution, turn_ids, related, turn_sources or {}
                        ),
                        **({"pinned": True} if pinned else {}),
                    },
                    importance=importance,
                    confidence=None,
                    source_turn_ids=turn_ids,
                    scope=None,
                    **_person_attrs(resolution),
                )
            case "strengthen" | "update":
                target = related[resolution.target_id]
                text = target.text if resolution.outcome == "strengthen" else resolution.text
                return MemoryOp(
                    op="update",
                    kind=target.kind,
                    target_id=target.id,
                    text=text,
                    attrs={
                        "source_note_ids": _merged(target, "source_note_ids", resolution.note_ids),
                        "related_ids": _merged(target, "related_ids", resolution.related_ids),
                        "source": "conversation",
                        **({"pinned": True} if pinned else {}),
                    },
                    importance=max(target.importance, importance),
                    confidence=None,
                    source_turn_ids=turn_ids,
                    scope=None,
                    **_person_attrs(resolution),
                )
            case "unresolved":
                quote = notes[0].attrs["quote"]
                return MemoryOp(
                    op="add",
                    kind="anticipation",
                    target_id=None,
                    text=f'Ask {self._owner.label} what he meant by "{quote}": {resolution.reason}',
                    attrs={
                        "trigger": "unresolved_marker",
                        "conversation_id": notes[0].attrs["conversation_id"],
                        "note_ids": resolution.note_ids,
                        "reason": resolution.reason,
                        "source": "conversation",
                        **({"pinned": True} if pinned else {}),
                    },
                    importance=ANTICIPATION_IMPORTANCE,
                    confidence=None,
                    source_turn_ids=turn_ids,
                    scope=None,
                )
        return None


def _person_attrs(resolution: MarkerResolution) -> dict[str, str | None]:
    """Returns the person fields of an `add` or `update` op; a `strengthen` op carries none."""
    if resolution.outcome == "strengthen":
        return {}
    return {
        "speaker_id": resolution.speaker_id,
        "subject_id": resolution.subject_id,
        "visibility": resolution.visibility,
    }


def _add_source(
    resolution: MarkerResolution,
    turn_ids: list[str],
    related: dict[str, Memory],
    turn_sources: dict[str, str],
) -> str:
    if any(turn_sources.get(turn_id) == "worker" for turn_id in turn_ids):
        return "worker"
    sources = {
        related[memory_id].attrs.get("source")
        for memory_id in resolution.related_ids
        if memory_id in related
    }
    for source in UNTRUSTED_SOURCES:
        if source in sources:
            return source
    return "owner"


def _broken(resolution: MarkerResolution, offered: dict[str, Memory]) -> str | None:
    target = offered.get(resolution.target_id)
    match resolution.outcome:
        case "add" if not (resolution.text and resolution.subject):
            return UNCLEAR
        case "update" if not resolution.text or target is None or target.kind not in UPDATE_KINDS:
            return UNCLEAR_TARGET
        case "strengthen" if target is None or target.kind != "fact":
            return UNCLEAR_TARGET
    return None


def _merged(target: Memory, key: str, ids: list[str]) -> list[str]:
    return list(dict.fromkeys([*target.attrs.get(key, []), *ids]))
