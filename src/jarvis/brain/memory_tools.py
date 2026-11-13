import time
from collections.abc import Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, ToolAnnotations, tool

from jarvis.brain.owner_turn import OwnerTurn
from jarvis.brain.provenance import Provenance
from jarvis.bus import EventBus
from jarvis.contracts import IdentityBand, TraceShown, TurnRecord
from jarvis.memory.embedder import Embedder
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.memory.retriever import Retriever
from jarvis.memory.turn_log import TurnLog
from jarvis.turns.off_record import OffRecord
from jarvis.turns.speaker_runs import SpeakerRuns

PERSON_SCHEMA = {
    "type": "object",
    "properties": {
        "person": {
            "type": "string",
            "description": "Who to recall about: 'me' for the person asking, or a person's name.",
        }
    },
    "required": ["person"],
}

MEMORY_ID_SCHEMA = {
    "type": "object",
    "properties": {
        "memory_id": {
            "type": "string",
            "description": "The memory's id, M-..., as recall_about, recall_deep or trace show it.",
        }
    },
    "required": ["memory_id"],
}

CORRECT_SCHEMA = {
    "type": "object",
    "properties": {
        "memory_id": {"type": "string", "description": "The memory's id, M-..."},
        "text": {
            "type": "string",
            "description": (
                "The corrected memory, written the way the memory reads, complete."
            ),
        },
    },
    "required": ["memory_id", "text"],
}

OFF_RECORD_SCHEMA = {
    "type": "object",
    "properties": {
        "on": {
            "type": "boolean",
            "description": "True to go off the record, false to go back on.",
        },
        "earlier": {
            "type": "boolean",
            "description": (
                "True to take the person's turn before this one and your reply to it off the "
                "record too, when they ask you to forget what they just said."
            ),
        },
    },
    "required": ["on"],
}

CLAIM_SCHEMA = {
    "type": "object",
    "properties": {
        "claim": {
            "type": "string",
            "description": (
                "The belief to trace, in words, for example 'Alex prefers the morning train'."
            ),
        }
    },
    "required": ["claim"],
}

READ_ONLY = ToolAnnotations(readOnlyHint=True)

OWNER_ONLY = "These changes follow the owner's own request; this one came from another voice."
NOTHING_FOUND = "Nothing you remember supports that; it may come from your general knowledge."


class MemoryTools:
    """System 1's tools over its own memory: recall, forget, restore, correct, unpin and trace.

    Forgetting, restoring, correcting, unpinning and going off the record follow the owner's
    own request: a typed turn, or a voice turn whose speaker runs are all the owner at band
    `known`. Going off the record marks the asking turn off the record as well.
    """

    def __init__(
        self,
        memories: MemoryRepository,
        retriever: Retriever,
        turns: TurnLog,
        persons: PersonStore,
        embedder: Embedder,
        provenance: Provenance,
        off_record: OffRecord,
        bus: EventBus,
        conversation: Callable[[], tuple[str | None, str | None]],
        speakers: SpeakerRuns | None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._memories = memories
        self._retriever = retriever
        self._turns = turns
        self._persons = persons
        self._embedder = embedder
        self._provenance = provenance
        self._record = off_record
        self._bus = bus
        self._conversation = conversation
        self._speakers = speakers
        self._clock = clock
        self._owner = OwnerTurn(turns, speakers)

    @property
    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the memory tools."""
        return [
            tool(
                "recall_about",
                "Returns what you remember about a person: their facts and preferences, the "
                "conversations you had and what you noted, for you to sum up in a few spoken "
                "sentences.",
                PERSON_SCHEMA,
                READ_ONLY,
            )(self._recall_about),
            tool(
                "forget",
                "Forgets a memory when the owner asks you to: find it first with recall_about, "
                "recall_deep or trace, then pass its id. The memory leaves every recall, and the "
                "owner can have it back with restore_memory.",
                MEMORY_ID_SCHEMA,
            )(self._forget),
            tool(
                "restore_memory",
                "Brings back a memory you were asked to forget, when the owner asks for it.",
                MEMORY_ID_SCHEMA,
            )(self._restore_memory),
            tool(
                "correct_memory",
                "Corrects a memory the owner says is wrong: pass its id and the corrected text. "
                "The old version is kept with the correction.",
                CORRECT_SCHEMA,
            )(self._correct_memory),
            tool(
                "unpin",
                "Releases a memory the owner once asked you to always keep in mind, when the "
                "owner asks you to let it go; it stays a memory and follows ordinary use from "
                "then on.",
                MEMORY_ID_SCHEMA,
            )(self._unpin),
            tool(
                "off_record",
                "Takes the conversation off the record when the owner asks, and back on when the "
                "owner asks; the record resumes by itself when the conversation ends. Off the "
                "record, the turns stay out of your memory, lessons and character. With "
                "`earlier`, the person's turn before this one and your reply to it go off the "
                "record too.",
                OFF_RECORD_SCHEMA,
            )(self._off_record),
            tool(
                "trace",
                "Shows where something you believe comes from: the memories and pages behind a "
                "claim, each with its source, for when someone asks why you think so.",
                CLAIM_SCHEMA,
                READ_ONLY,
            )(self._trace),
        ]

    async def _recall_about(self, args: dict[str, Any]) -> dict[str, Any]:
        turn = await self._turn()
        name = args["person"]
        if name.casefold() == "me":
            if turn is None:
                return _text("Ask who is speaking: this turn has an unidentified speaker.")
            person_id = OWNER if turn.channel == "text" else turn.person_id
            if person_id is None:
                return _text("Ask who is speaking: this turn has an unidentified speaker.")
            label = "you" if person_id == OWNER else await self._label(person_id)
        else:
            person_id = await self._resolve(name)
            if person_id is None:
                return _text(f"You know nobody called {name}.")
            label = await self._label(person_id)
        memories = await self._retriever.about(person_id, self._present(turn))
        if not memories:
            return _text(f"You remember nothing about {label} yet.")
        return _text("\n".join(f"{memory.kind} {memory.id}: {memory.text}" for memory in memories))

    async def _forget(self, args: dict[str, Any]) -> dict[str, Any]:
        turn_id = self._conversation()[1]
        if not await self._owner.holds(turn_id):
            return _text(OWNER_ONLY)
        memory = await self._memories.forget(args["memory_id"], self._clock(), turn_id)
        if memory is None:
            return _text(f"No active memory {args['memory_id']} that you can forget.")
        return _text(f"Forgot {memory.id}: {memory.text}")

    async def _restore_memory(self, args: dict[str, Any]) -> dict[str, Any]:
        turn_id = self._conversation()[1]
        if not await self._owner.holds(turn_id):
            return _text(OWNER_ONLY)
        memory = await self._memories.restore(args["memory_id"], self._clock())
        if memory is None:
            return _text(f"No forgotten memory {args['memory_id']}.")
        return _text(f"Restored {memory.id}: {memory.text}")

    async def _correct_memory(self, args: dict[str, Any]) -> dict[str, Any]:
        turn_id = self._conversation()[1]
        if not await self._owner.holds(turn_id):
            return _text(OWNER_ONLY)
        vector = (await self._embedder.documents([args["text"]]))[0]
        new_id = await self._memories.correct(
            args["memory_id"], args["text"], vector, turn_id, self._clock()
        )
        if new_id is None:
            return _text(f"No active memory {args['memory_id']} that you can correct.")
        return _text(f"Corrected {args['memory_id']}; the new version is {new_id}.")

    async def _unpin(self, args: dict[str, Any]) -> dict[str, Any]:
        turn_id = self._conversation()[1]
        if not await self._owner.holds(turn_id):
            return _text(OWNER_ONLY)
        if not await self._memories.set_pin(args["memory_id"], False):
            return _text(f"No active memory {args['memory_id']}.")
        return _text(f"Unpinned {args['memory_id']}.")

    async def _off_record(self, args: dict[str, Any]) -> dict[str, Any]:
        turn_id = self._conversation()[1]
        if not await self._owner.holds(turn_id):
            return _text(OWNER_ONLY)
        on = args["on"]
        if not self._record.switch(on, self._clock()):
            return _text("Already off the record." if on else "Already on the record.")
        if on:
            await self._turns.set_off_record(turn_id)
            if args.get("earlier"):
                await self._earlier_off_record(turn_id)
                return _text(
                    "Off the record, with the turn before this one, until the owner asks to go "
                    "back on or this conversation ends."
                )
        return _text(
            "Off the record until the owner asks to go back on or this conversation ends."
            if on
            else "Back on the record."
        )

    async def _earlier_off_record(self, turn_id: str | None) -> None:
        turn = None if turn_id is None else await self._turns.get(turn_id)
        if turn is None:
            return
        for record in await self._turns.recent(2, before_ts=turn.t_start):
            if record.conversation_id == turn.conversation_id:
                await self._turns.set_off_record(record.turn_id)

    async def _trace(self, args: dict[str, Any]) -> dict[str, Any]:
        turn = await self._turn()
        lines = await self._provenance.trace(
            args["claim"], self._present(turn), "" if turn is None else turn.text
        )
        self._bus.publish(TraceShown(ts=self._clock(), claim=args["claim"], lines=lines))
        return _text("\n".join(lines) if lines else NOTHING_FOUND)

    async def _turn(self) -> TurnRecord | None:
        turn_id = self._conversation()[1]
        return None if turn_id is None else await self._turns.get(turn_id)

    def _present(self, turn: TurnRecord | None) -> dict[str, IdentityBand]:
        if turn is None:
            return {}
        if turn.channel == "text":
            return {OWNER: "known"}
        heard = self._speakers.of(turn.utterance_id) if self._speakers is not None else None
        if heard is None:
            return {}
        return {run.person_id: run.band for run in heard.runs if run.person_id}

    async def _resolve(self, name: str) -> str | None:
        persons = await self._persons.persons()
        for person in persons:
            if person.person_id == name:
                return person.person_id
        for person in persons:
            names = [person.name, *await self._persons.names(person.person_id)]
            if any(stored is not None and stored.casefold() == name.casefold() for stored in names):
                return person.person_id
        return None

    async def _label(self, person_id: str) -> str:
        person = await self._persons.get(person_id)
        if person is None:
            return "that person"
        if person.name:
            return person.name
        if person.guest_number is not None:
            return f"Guest {person.guest_number}"
        return "that person"


def _text(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}
