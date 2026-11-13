import json
import sqlite3
import time
from collections import Counter
from collections.abc import Iterator
from typing import Any, get_args

import numpy as np
from loguru import logger

from jarvis.config.memory_config import MemoryConfig
from jarvis.contracts import Memory, MemoryAuthor, MemoryKind, MemoryOp
from jarvis.ids import new_id
from jarvis.memory import scoring
from jarvis.memory.database import Database
from jarvis.memory.embedder import Embedder
from jarvis.memory.injection_scan import InjectionScanner
from jarvis.memory.lost_write_error import LostWriteError
from jarvis.memory.read_back import require, verify

LESSON_KINDS = frozenset({"preference", "lesson"})
RESPONDER_KINDS = frozenset({"note"})
OWNER_EDIT_KINDS = (
    "episode",
    "fact",
    "preference",
    "stance",
    "anticipation",
    "note",
    "reflection",
    "gist",
)
ABOUT_KINDS = ("episode", "fact", "preference", "stance", "anticipation", "note", "reflection")

OWNERSHIP: dict[str, frozenset[str]] = {
    "lessons": LESSON_KINDS,
    "responder": RESPONDER_KINDS,
    "owner": frozenset(OWNER_EDIT_KINDS),
    "sleep_agent": frozenset(get_args(MemoryKind)) - LESSON_KINDS - RESPONDER_KINDS,
}

ANNOTATE_KEYS = frozenset(
    {
        "verified_sha256",
        "verified_ts",
        "verify_failures",
        "encounters",
        "last_encounter_ts",
        "next_review_ts",
        "page_sha256",
        "reconciled_ts",
    }
)

COLUMNS = (
    "id, kind, text, attrs, importance, strength, access_count, last_accessed_ts, created_ts, "
    "valid_from, valid_to, supersedes_id, confidence, status, source_turn_ids, scope, "
    "speaker_id, subject_id, visibility, core_rank"
)

MEMORY_SOURCES = frozenset({"owner", "conversation", "heartbeat", "worker", "reflection"})
OWNER_AUTHORS = frozenset({"lessons", "responder"})


class MemoryRepository:
    """The only writer of `memories`, `memory_vec` and `memory_fts`.

    Author `lessons` writes kinds `preference` and `lesson`; author `responder` writes kind `note`
    with `add` ops only; author `owner` writes `update` ops on the owner-editable kinds; author
    `sleep_agent` writes every other kind. Every inserted memory is
    indexed in `memory_vec` and `memory_fts` in the transaction that inserts it. Every inserted
    or updated memory carries `attrs.source`; a memory of a source in
    `memory.injection_scan.untrusted_sources` whose text matches a configured pattern carries
    `attrs.flagged` and logs a WARNING.

    `forget` archives an active owner-editable memory with `attrs.forgotten`; `restore` brings a
    forgotten memory back to the active set; `correct` writes the corrected text as the owner's
    successor and archives the version it replaces; `set_pin` sets `attrs.pinned`; `about` lists
    what memory holds about or from a person; `created_since` lists the memories of given kinds
    created since a time; `episode_of` finds the episode of a conversation.
    """

    def __init__(self, database: Database, embedder: Embedder, config: MemoryConfig) -> None:
        self._database = database
        self._embedder = embedder
        self._initial_stability = config.initial_stability_days
        self._guard = config.stability_guard_days
        self._scanner = InjectionScanner(config.injection_scan)

    async def apply(
        self,
        ops: list[MemoryOp],
        author: MemoryAuthor,
        run_id: str,
        vectors: np.ndarray | None = None,
    ) -> list[str]:
        """Applies `ops` in order, in one transaction, as `author` within SDK run `run_id`.

        `add` inserts a memory with the op's `speaker_id`, `subject_id` and `visibility`.
        `update` archives the target (`status="archived"`, `valid_to=now`) and inserts its
        successor with `supersedes_id` set; the successor keeps the target's kind and
        `core_rank`, takes each other field the op sets and keeps the target's remaining fields,
        with the op's `attrs` merged over the target's. `archive` archives the target.
        `touch` counts one use now, as `use` does. `annotate` merges the op's `attrs`, keys of
        `ANNOTATE_KEYS`
        only, into the target's `attrs` in place; the row keeps its id and its embedding.

        Args:
            ops: The operations to apply.
            author: The writing component, `sleep_agent`, `lessons`, `responder` or `owner`.
            run_id: The SDK run that produced the operations.
            vectors: One embedding row per `add` and `update` op, in op order; the embedder
                computes them when None.

        Returns:
            One id per op: the new memory for `add` and `update`, the target for `archive`,
            `touch` and `annotate`.

        Before the commit, the same db-thread call reads back every affected row: each inserted
        memory and its `memory_vec` row hold every column written, each archived or superseded
        target is archived with its `valid_to` set, each used target holds its new count,
        strength and access time, and each annotated target holds the merged keys.

        Raises:
            ValueError: `author` is unknown; author `responder` sends an op other than `add`;
                author `owner` sends an op other than `update`; an
                `add` op's kind or a target's stored kind belongs to another author; an `update`
                op's kind differs from its target's; an `annotate` op sets a key outside
                `ANNOTATE_KEYS`; a target is absent; an `update` or `archive` target is archived;
                or the batch names one target in more than one `update` or `archive`.
            LostWriteError: An affected row is absent or differs from its expected state on
                read-back.
        """
        owned = OWNERSHIP.get(author)
        if owned is None:
            raise ValueError(f"unknown author {author!r}")
        if author == "responder" and any(op.op != "add" for op in ops):
            raise ValueError("author 'responder' sends add ops only")
        if author == "owner" and any(op.op != "update" for op in ops):
            raise ValueError("author 'owner' sends update ops only")
        for op in ops:
            if op.op == "annotate" and not op.attrs.keys() <= ANNOTATE_KEYS:
                keys = ", ".join(sorted(op.attrs.keys() - ANNOTATE_KEYS))
                raise ValueError(f"annotate of {op.target_id} sets unannotatable keys {keys}")
        replaced = Counter(op.target_id for op in ops if op.op in ("update", "archive"))
        repeated = [target_id for target_id, n in replaced.items() if n > 1]
        if repeated:
            raise ValueError(f"batch updates or archives {', '.join(repeated)} more than once")
        targets = {
            memory.id: memory
            for memory in await self.get([op.target_id for op in ops if op.op != "add"])
        }
        for op in ops:
            kind = op.kind if op.op == "add" else _target(op, targets).kind
            if kind not in owned:
                raise ValueError(f"author {author!r} cannot write memories of kind {kind!r}")
            if op.op == "update" and op.kind != kind:
                raise ValueError(f"update of {op.target_id} changes kind {kind!r} to {op.kind!r}")
            if op.op in ("update", "archive") and targets[op.target_id].status == "archived":
                raise ValueError(f"{op.op} of {op.target_id} targets an archived memory")
        ops = [self._scanned(op, author, targets) for op in ops]
        if vectors is None:
            texts = [
                targets[op.target_id].text if op.text is None else op.text
                for op in ops
                if op.op in ("add", "update")
            ]
            vectors = await self._embedder.documents(texts) if texts else []
        rows = iter(vectors)
        ids = await self._database.run(
            lambda connection: self._write(connection, ops, targets, rows, author, run_id)
        )
        logger.info("{} applied {} memory ops in run {}", author, len(ops), run_id)
        return ids

    def _scanned(self, op: MemoryOp, author: MemoryAuthor, targets: dict[str, Memory]) -> MemoryOp:
        if op.op not in ("add", "update"):
            return op
        target = targets.get(op.target_id) if op.op == "update" else None
        source = _source(op, author, target)
        attrs = {**op.attrs, "source": source}
        text = op.text if op.text is not None or target is None else target.text
        hit = self._scanner.scan(text or "") if self._scanner.scans(source) else None
        if hit is None:
            if target is not None and "flagged" in target.attrs:
                attrs["flagged"] = None
        else:
            attrs["flagged"] = {"category": hit.category, "pattern": hit.pattern}
            logger.warning(
                "Memory of kind {} from {} source flagged: {} matched {}",
                op.kind,
                source,
                hit.category,
                hit.pattern,
            )
            logger.debug(
                "Memory of kind {} from {} source flagged: {} matched {!r} ({})",
                op.kind,
                source,
                _snippet(text or ""),
                hit.category,
                hit.pattern,
            )
        return op.model_copy(update={"attrs": attrs})

    async def use(self, uses: list[tuple[str, float]]) -> None:
        """Counts each use of a memory at its time, in time order.

        A use adds one to `access_count`, moves `last_accessed_ts` to the use when later, and
        grows `strength`, the memory's stability in days, by `scoring.next_stability` over the days
        since the previous use.

        Raises:
            ValueError: A memory of `uses` is absent.
            LostWriteError: A used memory holds another count, strength or access time on read-back.
        """
        await self._database.run(lambda connection: self._use(connection, uses))

    async def rank_core(self, ranks: dict[str, int]) -> None:
        """Sets `core_rank` on the memories of `ranks` and clears it on every other memory.

        Any author may rank the core. Before the commit, the same db-thread call reads back that
        the memories holding a `core_rank` are exactly those of `ranks`, each with its rank.

        Args:
            ranks: The rank of each core memory by id, 1 first.

        Raises:
            ValueError: A memory of `ranks` is absent.
            LostWriteError: The ranks read back differ from `ranks`.
        """
        await self._database.run(lambda connection: _rank_core(connection, ranks))

    async def core(self) -> list[Memory]:
        """Returns the active, unflagged memories holding a `core_rank`, in rank order."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT {COLUMNS} FROM memories WHERE core_rank IS NOT NULL "
                "AND status = 'active' AND json_extract(attrs, '$.flagged') IS NULL "
                "ORDER BY core_rank"
            ).fetchall()
        )
        return [_memory(row) for row in rows]

    async def by_kind(self, kinds: list[MemoryKind], status: str = "active") -> list[Memory]:
        """Returns the memories of `kinds` with `status`, oldest first."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT {COLUMNS} FROM memories WHERE kind IN (SELECT value FROM json_each(?)) "
                "AND status = ? ORDER BY created_ts",
                (json.dumps(kinds), status),
            ).fetchall()
        )
        return [_memory(row) for row in rows]

    async def forget(self, memory_id: str, now: float, turn_id: str | None) -> Memory | None:
        """Archives the active memory `memory_id` as forgotten and returns it.

        The row stays: `status` becomes archived, `valid_to` is `now` and `attrs.forgotten`
        holds the time and the turn of the request. Returns None when no active memory of an
        owner-editable kind has that id.
        """
        changed = await self._database.run(
            lambda connection: _forget(connection, memory_id, now, turn_id)
        )
        return await self._one(memory_id) if changed else None

    async def restore(self, memory_id: str, now: float) -> Memory | None:
        """Returns a forgotten memory to the active set and returns it.

        The row becomes active with `valid_to` cleared, `attrs.forgotten` removed and
        `attrs.restored_ts` set to `now`. None when no forgotten memory has that id.
        """
        changed = await self._database.run(lambda connection: _restore(connection, memory_id, now))
        return await self._one(memory_id) if changed else None

    async def correct(
        self,
        memory_id: str,
        text: str,
        vector: np.ndarray,
        turn_id: str | None,
        now: float,
    ) -> str | None:
        """Writes `text` as the successor of the active memory `memory_id` and returns the new id.

        The old version stays archived behind `supersedes_id`, and the successor's
        `attrs.correction` holds the time, the turn and the old text. None when no active memory
        of an owner-editable kind has that id.
        """
        target = await self._one(memory_id)
        if target is None or target.status != "active" or target.kind not in OWNER_EDIT_KINDS:
            return None
        correction = MemoryOp(
            op="update",
            kind=target.kind,
            target_id=memory_id,
            text=text,
            attrs={"correction": {"ts": now, "turn_id": turn_id, "old_text": target.text}},
            importance=None,
            confidence=1.0,
            source_turn_ids=[] if turn_id is None else [turn_id],
            scope=None,
        )
        [new_id] = await self.apply(
            [correction], author="owner", run_id=f"owner:{turn_id}", vectors=vector[None, :]
        )
        return new_id

    async def set_pin(self, memory_id: str, pinned: bool) -> bool:
        """Sets `attrs.pinned` of the active memory `memory_id`; returns whether a row changed."""
        return await self._database.run(lambda connection: _set_pin(connection, memory_id, pinned))

    async def about(self, person_id: str) -> list[Memory]:
        """Returns the active memories about or spoken by `person_id`, most important first."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT {COLUMNS} FROM memories m WHERE m.status = 'active' "
                "AND (m.subject_id = ? OR m.speaker_id = ?) "
                "AND m.kind IN (SELECT value FROM json_each(?)) "
                "AND json_extract(m.attrs, '$.flagged') IS NULL "
                "AND m.id NOT IN (SELECT supersedes_id FROM memories "
                "WHERE supersedes_id IS NOT NULL) "
                "ORDER BY m.importance DESC, m.created_ts DESC LIMIT 1000",
                (person_id, person_id, json.dumps(ABOUT_KINDS)),
            ).fetchall()
        )
        return [_memory(row) for row in rows]

    async def created_since(self, kinds: list[str], ts: float) -> list[Memory]:
        """Returns the active memories of `kinds` created at or after `ts`, oldest first."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT {COLUMNS} FROM memories WHERE status = 'active' "
                "AND kind IN (SELECT value FROM json_each(?)) AND created_ts >= ? "
                "ORDER BY created_ts",
                (json.dumps(kinds), ts),
            ).fetchall()
        )
        return [_memory(row) for row in rows]

    async def episode_of(self, conversation_id: str) -> Memory | None:
        """Returns the newest active episode of the conversation, or None."""
        row = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT {COLUMNS} FROM memories WHERE kind = 'episode' AND status = 'active' "
                "AND json_extract(attrs, '$.conversation_id') = ? "
                "ORDER BY created_ts DESC LIMIT 1",
                (conversation_id,),
            ).fetchone()
        )
        return None if row is None else _memory(row)

    async def get(self, ids: list[str]) -> list[Memory]:
        """Returns the memories with `ids`, in the order of `ids`."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT {COLUMNS} FROM memories WHERE id IN (SELECT value FROM json_each(?))",
                (json.dumps(ids),),
            ).fetchall()
        )
        by_id = {row["id"]: _memory(row) for row in rows}
        return [by_id[memory_id] for memory_id in ids if memory_id in by_id]

    async def _one(self, memory_id: str) -> Memory | None:
        memories = await self.get([memory_id])
        return memories[0] if memories else None

    async def flagged_ids(self) -> set[str]:
        """Returns the ids of the memories whose text matched an injection pattern."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                "SELECT id FROM memories WHERE json_extract(attrs, '$.flagged') IS NOT NULL"
            ).fetchall()
        )
        return {row[0] for row in rows}

    async def active_gist(self, page: str) -> Memory | None:
        """Returns the active gist of the wiki page `page`, or None when it has none."""
        row = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT {COLUMNS} FROM memories WHERE kind = 'gist' AND status = 'active' "
                "AND json_extract(attrs, '$.page') = ? ORDER BY created_ts DESC LIMIT 1",
                (page,),
            ).fetchone()
        )
        return None if row is None else _memory(row)

    async def gists_due(self, now: float) -> list[Memory]:
        """Returns the active gists with `attrs.next_review_ts` at most `now`, earliest first."""
        rows = await self._database.run(
            lambda connection: connection.execute(
                f"SELECT {COLUMNS} FROM memories WHERE kind = 'gist' AND status = 'active' "
                "AND json_extract(attrs, '$.next_review_ts') <= ? "
                "ORDER BY json_extract(attrs, '$.next_review_ts')",
                (now,),
            ).fetchall()
        )
        return [_memory(row) for row in rows]

    def _write(
        self,
        connection: sqlite3.Connection,
        ops: list[MemoryOp],
        targets: dict[str, Memory],
        vectors: Iterator[np.ndarray],
        author: str,
        run_id: str,
    ) -> list[str]:
        now = time.time()
        ids = []
        expected: dict[str, dict[str, Any]] = {}
        indexed: list[dict[str, Any]] = []
        for op in ops:
            match op.op:
                case "add":
                    memory = _added(op, now, self._initial_stability)
                    vector = next(vectors)
                    _insert(connection, memory, vector, author, run_id)
                    ids.append(memory.id)
                    expected[memory.id] = _row(memory, author, run_id)
                    indexed.append(_indexed(memory, vector))
                case "update":
                    target = targets[op.target_id]
                    _archive(connection, target.id, now)
                    memory = _updated(op, target, now)
                    vector = next(vectors)
                    _insert(connection, memory, vector, author, run_id)
                    ids.append(memory.id)
                    expected.setdefault(target.id, {}).update(_archived(now))
                    expected[memory.id] = _row(memory, author, run_id)
                    indexed.append({"memory_id": target.id, "status": "archived"})
                    indexed.append(_indexed(memory, vector))
                case "archive":
                    _archive(connection, op.target_id, now)
                    ids.append(op.target_id)
                    expected.setdefault(op.target_id, {}).update(_archived(now))
                    indexed.append({"memory_id": op.target_id, "status": "archived"})
                case "touch":
                    target = targets[op.target_id]
                    self._use(connection, [(op.target_id, now)])
                    ids.append(op.target_id)
                    self._used(
                        expected.setdefault(op.target_id, {}),
                        target.access_count,
                        target.strength,
                        target.last_accessed_ts,
                        now,
                    )
                case "annotate":
                    _annotate(connection, op.target_id, op.attrs)
                    ids.append(op.target_id)
                    fields = expected.setdefault(op.target_id, {})
                    fields.setdefault("merged_attrs", {}).update(op.attrs)
        _verify(connection, expected)
        verify(connection, "memory_vec", ("memory_id",), indexed)
        return ids

    def _use(self, connection: sqlite3.Connection, uses: list[tuple[str, float]]) -> None:
        ordered = sorted(uses, key=lambda use: use[1])
        ids = list(dict.fromkeys(memory_id for memory_id, _ in ordered))
        stored = {row["id"]: row for row in require(connection, "memories", "id", ids)}
        expected: dict[str, dict[str, Any]] = {}
        for memory_id, ts in ordered:
            row = stored[memory_id]
            self._used(
                expected.setdefault(memory_id, {}),
                row["access_count"],
                row["strength"],
                row["last_accessed_ts"],
                ts,
            )
        connection.executemany(
            "UPDATE memories SET access_count = :access_count, strength = :strength, "
            "last_accessed_ts = :last_accessed_ts WHERE id = :id",
            [{"id": memory_id, **fields} for memory_id, fields in expected.items()],
        )
        _verify(connection, expected)

    def _used(
        self,
        fields: dict[str, Any],
        access_count: int,
        strength: float,
        last_accessed_ts: float,
        ts: float,
    ) -> None:
        fields["access_count"] = fields.get("access_count", access_count) + 1
        previous = fields.get("last_accessed_ts", last_accessed_ts)
        fields["strength"] = scoring.next_stability(
            fields.get("strength", strength), (ts - previous) / 86400, self._guard
        )
        fields["last_accessed_ts"] = max(previous, ts)


def _source(op: MemoryOp, author: MemoryAuthor, target: Memory | None) -> str:
    declared = op.attrs.get("source")
    if declared in MEMORY_SOURCES:
        return declared
    if target is not None and target.attrs.get("source") in MEMORY_SOURCES:
        return target.attrs["source"]
    if author in OWNER_AUTHORS:
        return "owner"
    origin = op.attrs.get("origin")
    if origin is None and target is not None:
        origin = target.attrs.get("origin")
    if op.kind == "gist" and isinstance(origin, str):
        if origin.startswith("worker:"):
            return "worker"
        if origin.startswith("heartbeat:"):
            return "heartbeat"
    if op.kind == "reflection":
        return "reflection"
    return "conversation"


def _snippet(text: str) -> str:
    return " ".join(text.split())[:80]


def _added(op: MemoryOp, now: float, strength: float) -> Memory:
    return Memory(
        id=new_id("M"),
        kind=op.kind,
        text=op.text,
        attrs=op.attrs,
        importance=op.importance,
        strength=strength,
        last_accessed_ts=now,
        created_ts=now,
        valid_from=now,
        valid_to=None,
        supersedes_id=None,
        confidence=0.7 if op.confidence is None else op.confidence,
        status="active",
        source_turn_ids=op.source_turn_ids,
        scope=op.scope,
        speaker_id=op.speaker_id,
        subject_id=op.subject_id,
        visibility=op.visibility,
    )


def _updated(op: MemoryOp, target: Memory, now: float) -> Memory:
    attrs = {**target.attrs, **op.attrs}
    if op.attrs.get("flagged", False) is None:
        attrs.pop("flagged", None)
    return target.model_copy(
        update={
            "id": new_id("M"),
            "kind": op.kind,
            "text": target.text if op.text is None else op.text,
            "attrs": attrs,
            "importance": target.importance if op.importance is None else op.importance,
            "confidence": target.confidence if op.confidence is None else op.confidence,
            "scope": target.scope if op.scope is None else op.scope,
            "speaker_id": target.speaker_id if op.speaker_id is None else op.speaker_id,
            "subject_id": target.subject_id if op.subject_id is None else op.subject_id,
            "visibility": (
                op.visibility if "visibility" in op.model_fields_set else target.visibility
            ),
            "source_turn_ids": list(dict.fromkeys(target.source_turn_ids + op.source_turn_ids)),
            "last_accessed_ts": now,
            "created_ts": now,
            "valid_from": now,
            "valid_to": None,
            "supersedes_id": target.id,
            "status": "active",
        }
    )


def _insert(
    connection: sqlite3.Connection, memory: Memory, vector: np.ndarray, author: str, run_id: str
) -> None:
    cursor = connection.execute(
        f"INSERT INTO memories ({COLUMNS}, author, run_id) VALUES (:id, :kind, :text, :attrs, "
        ":importance, :strength, :access_count, :last_accessed_ts, :created_ts, :valid_from, "
        ":valid_to, :supersedes_id, :confidence, :status, :source_turn_ids, :scope, :speaker_id, "
        ":subject_id, :visibility, :core_rank, :author, :run_id)",
        _row(memory, author, run_id),
    )
    connection.execute(
        "INSERT INTO memory_fts (rowid, text) VALUES (?, ?)", (cursor.lastrowid, memory.text)
    )
    connection.execute(
        "INSERT INTO memory_vec (memory_id, embedding, kind, status) VALUES (?, ?, ?, ?)",
        (memory.id, vector.tobytes(), memory.kind, memory.status),
    )


def _forget(
    connection: sqlite3.Connection, memory_id: str, now: float, turn_id: str | None
) -> bool:
    cursor = connection.execute(
        "UPDATE memories SET status = 'archived', valid_to = ?, "
        "attrs = json_set(attrs, '$.forgotten', json(?)) "
        "WHERE id = ? AND status = 'active' "
        "AND kind IN (SELECT value FROM json_each(?))",
        (
            now,
            json.dumps({"ts": now, "turn_id": turn_id}),
            memory_id,
            json.dumps(OWNER_EDIT_KINDS),
        ),
    )
    if cursor.rowcount == 0:
        return False
    connection.execute(
        "UPDATE memory_vec SET status = 'archived' WHERE memory_id = ?", (memory_id,)
    )
    return True


def _restore(connection: sqlite3.Connection, memory_id: str, now: float) -> bool:
    cursor = connection.execute(
        "UPDATE memories SET status = 'active', valid_to = NULL, "
        "attrs = json_set(json_remove(attrs, '$.forgotten'), '$.restored_ts', ?) "
        "WHERE id = ? AND json_extract(attrs, '$.forgotten') IS NOT NULL",
        (now, memory_id),
    )
    if cursor.rowcount == 0:
        return False
    connection.execute(
        "UPDATE memory_vec SET status = 'active' WHERE memory_id = ?", (memory_id,)
    )
    return True


def _set_pin(connection: sqlite3.Connection, memory_id: str, pinned: bool) -> bool:
    cursor = connection.execute(
        "UPDATE memories SET attrs = json_set(attrs, '$.pinned', json(?)) "
        "WHERE id = ? AND status = 'active'",
        ("true" if pinned else "false", memory_id),
    )
    return cursor.rowcount > 0


def _archive(connection: sqlite3.Connection, memory_id: str, now: float) -> None:
    connection.execute(
        "UPDATE memories SET status = 'archived', valid_to = ? WHERE id = ?", (now, memory_id)
    )
    connection.execute(
        "UPDATE memory_vec SET status = 'archived' WHERE memory_id = ?", (memory_id,)
    )


def _rank_core(connection: sqlite3.Connection, ranks: dict[str, int]) -> None:
    require(connection, "memories", "id", list(ranks))
    connection.execute(
        "UPDATE memories SET core_rank = NULL WHERE core_rank IS NOT NULL "
        "AND id NOT IN (SELECT value FROM json_each(?))",
        (json.dumps(list(ranks)),),
    )
    connection.executemany(
        "UPDATE memories SET core_rank = ? WHERE id = ?",
        [(rank, memory_id) for memory_id, rank in ranks.items()],
    )
    stored = dict(
        connection.execute(
            "SELECT id, core_rank FROM memories WHERE core_rank IS NOT NULL"
        ).fetchall()
    )
    lost = sorted(
        memory_id
        for memory_id in stored.keys() | ranks.keys()
        if stored.get(memory_id) != ranks.get(memory_id)
    )
    if lost:
        raise LostWriteError("memories", lost)


def _annotate(connection: sqlite3.Connection, memory_id: str, attrs: dict[str, Any]) -> None:
    connection.execute(
        "UPDATE memories SET attrs = json_patch(attrs, ?) WHERE id = ?",
        (json.dumps(attrs), memory_id),
    )


def _target(op: MemoryOp, targets: dict[str, Memory]) -> Memory:
    if op.target_id not in targets:
        raise ValueError(f"{op.op} target {op.target_id} is absent")
    return targets[op.target_id]


def _row(memory: Memory, author: str, run_id: str) -> dict[str, Any]:
    return {
        **memory.model_dump(),
        "attrs": json.dumps(memory.attrs),
        "source_turn_ids": json.dumps(memory.source_turn_ids),
        "author": author,
        "run_id": run_id,
    }


def _indexed(memory: Memory, vector: np.ndarray) -> dict[str, Any]:
    return {
        "memory_id": memory.id,
        "embedding": vector.tobytes(),
        "kind": memory.kind,
        "status": memory.status,
    }


def _archived(now: float) -> dict[str, Any]:
    return {"status": "archived", "valid_to": now}


def _verify(connection: sqlite3.Connection, expected: dict[str, dict[str, Any]]) -> None:
    rows = connection.execute(
        "SELECT * FROM memories WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps(list(expected)),),
    ).fetchall()
    stored = {row["id"]: row for row in rows}
    lost = [
        memory_id
        for memory_id, fields in expected.items()
        if memory_id not in stored or not _holds(stored[memory_id], fields)
    ]
    if lost:
        raise LostWriteError("memories", lost)


def _holds(row: sqlite3.Row, fields: dict[str, Any]) -> bool:
    attrs = json.loads(row["attrs"])
    return all(
        {key: attrs.get(key) for key in value} == value
        if name == "merged_attrs"
        else row[name] == value
        for name, value in fields.items()
    )


def _memory(row: sqlite3.Row) -> Memory:
    return Memory.model_validate(
        {
            **row,
            "attrs": json.loads(row["attrs"]),
            "source_turn_ids": json.loads(row["source_turn_ids"]),
        }
    )
