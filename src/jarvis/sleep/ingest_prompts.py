from jarvis.contracts import HeartbeatRecord, Memory, TurnRecord
from jarvis.sleep.contested_draft import BATCH_PREFIX, ContestedDraft, Draft
from jarvis.sleep.fact_draft import FactDraft

RELATED_WINDOW = 6


class IngestPrompts:
    """Renders the text of the ingest and ops queries."""

    @staticmethod
    def window(marker: Memory, turns: list[TurnRecord]) -> str:
        """Returns the hint and the turns from `RELATED_WINDOW` before the marker to one after.

        Args:
            marker: The remember marker whose turn locates the window.
            turns: The conversation's turns, in order.
        """
        index = next(
            i for i, turn in enumerate(turns) if turn.turn_id == marker.attrs["turn_id"]
        )
        lines = [turn.text for turn in turns[max(0, index - RELATED_WINDOW) : index + 2]]
        hint = marker.attrs.get("hint")
        return "\n".join([hint, *lines] if hint else lines)

    @staticmethod
    def memories(memories: list[Memory]) -> str:
        """Returns one line per memory, or `none` for an empty list."""
        return (
            "\n".join(f"[{memory.id}] {memory.kind}: {memory.text}" for memory in memories)
            or "none"
        )

    @staticmethod
    def markers(markers: list[Memory], related: dict[str, list[Memory]]) -> str:
        """Returns one block per marker, carrying its related memories.

        Args:
            markers: The conversation's remember markers.
            related: The memories offered with each marker, by marker id.
        """
        blocks = []
        for marker in markers:
            attrs = marker.attrs
            hint = f', hint "{attrs["hint"]}"' if attrs.get("hint") else ""
            lines = [
                f'[{marker.id}] turn {attrs["turn_id"]}, about {attrs["about"]}{hint}: '
                f'"{attrs["quote"]}"'
            ]
            lines += [
                f"    related [{memory.id}] {memory.kind}: {memory.text}"
                for memory in related[marker.id]
            ]
            blocks.append("\n".join(lines))
        return "\n".join(blocks) or "none"

    @staticmethod
    def ingest(
        transcript: str,
        records: str,
        markers: str,
        names: str,
        presence: str,
        findings: list[HeartbeatRecord],
    ) -> str:
        """Returns the text of the first query of a sleep pass."""
        heartbeat = "\n".join(
            f"[{finding.tick_id}] {finding.page}: {finding.summary}" for finding in findings
        )
        return (
            f"Transcript:\n{transcript}\n\n"
            f"Task records, one line per worker task:\n{records}\n\n"
            "Remember markers, each with the memories related to the talk around it:\n"
            f"{markers}\n\n"
            f"Names corrected during the conversation, heard form first:\n{names}\n\n"
            f"Presence during the conversation, one line per minute:\n{presence}\n\n"
            f"Heartbeat findings awaiting ingest:\n{heartbeat or 'none'}"
        )

    @staticmethod
    def ops(contested: list[ContestedDraft], drafts: list[Draft]) -> str:
        """Returns the text of the second query of a sleep pass."""
        blocks = []
        for index, candidate in enumerate(contested):
            draft = candidate.draft
            if isinstance(draft, FactDraft):
                head = f"[{index}] fact about {draft.subject}: {draft.text}"
            else:
                evidence = ", ".join(draft.evidence_refs)
                head = (
                    f"[{index}] stance on {draft.topic}, confidence {draft.confidence:.2f}, "
                    f"evidence {evidence}: {draft.text}"
                )
            lines = [head]
            lines += [
                f"    existing [{memory.id}] confidence {memory.confidence:.2f}: {memory.text}"
                for memory in candidate.stored
            ]
            lines += [
                f"    earlier draft [{BATCH_PREFIX}{earlier}] {IngestPrompts.draft_line(
                    drafts[earlier]
                )}"
                for earlier in candidate.batch
            ]
            blocks.append("\n".join(lines))
        return "Candidates:\n" + "\n".join(blocks)

    @staticmethod
    def draft_line(draft: Draft) -> str:
        """Returns one line naming a fact's subject or a stance's topic."""
        if isinstance(draft, FactDraft):
            return f"fact about {draft.subject}: {draft.text}"
        return f"stance on {draft.topic}: {draft.text}"
