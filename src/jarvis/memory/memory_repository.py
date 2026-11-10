import json
import re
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
from jarvis.memory.database import Database
from jarvis.memory.embedder import Embedder
from jarvis.memory.injection_scan import InjectionScanner
from jarvis.memory.lost_write_error import LostWriteError
from jarvis.memory.read_back import require, verify

LESSON_KINDS = frozenset({"preference", "lesson"})
RESPONDER_KINDS = frozenset({"note"})
TASK_WORD = re.compile(r"\b(task|tasks|research|worker|question|comparison)\b", re.I)
OPEN_CLAIM = re.compile(r"\b(still|remain\w*|stays?)\b.*\b(open|running|queued|pending)\b", re.I)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")
CLEANUP_RUN_ID = "task-state-cleanup"

OWNERSHIP: dict[str, frozenset[str]] = {
    "lessons": LESSON_KINDS,
    "responder": RESPONDER_KINDS,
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
    with `add` ops only; author `sleep_agent` writes every other kind. Every inserted memory is
    indexed in `memory_vec` and `memory_fts` in the transaction that inserts it. Every inserted
    or updated memory carries `attrs.source`; a memory of a source in
    `memory.injection_scan.untrusted_sources` whose text matches a configured pattern carries
    `attrs.flagged` and logs a WARNING.
    """

    def __init__(self, database: Database, embedder: Embedder, config: MemoryConfig):
        self._database = database
        self._embedder = embedder
        self._strength_cap = config.strength_cap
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
        `touch` counts one access. `annotate` merges the op's `attrs`, keys of `ANNOTATE_KEYS`
        only, into the target's `attrs` in place; the row keeps its id and its embedding.

        Args:
            ops: The operations to apply.
            author: The writing component, `sleep_agent`, `lessons` or `responder`.
            run_id: The SDK run that produced the operations.
            vectors: One embedding row per `add` and `update` op, in op order; the embedder
                computes them when None.

        Returns:
            One id per op: the new memory for `add` and `update`, the target for `archive`,
            `touch` and `annotate`.

        Before the commit, the same db-thread call reads back every affected row: each inserted
        memory and its `memory_vec` row hold every column written, each archived or superseded
        target is archived with its `valid_to` set, each touched target holds its new count,
        strength and access time, and each annotated target holds the merged keys.

        Raises:
            ValueError: `author` is unknown; author `responder` sends an op other than `add`; an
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
                "Memory of kind {} from {} source flagged: {} matched {!r} ({})",
                op.kind,
                source,
                _snippet(text or ""),
                hit.category,
                hit.pattern,
            )
        return op.model_copy(update={"attrs": attrs})

    async def touch(self, ids: list[str]):
        """Counts one access of each memory and doubles its `strength` up to the cap.

        Raises:
            ValueError: A memory of `ids` is absent.
            LostWriteError: A touched memory holds another count, strength or access time on
                read-back.
        """
        now = time.time()
        await self._database.run(lambda connection: self._touch_verified(connection, ids, now))

    async def rank_core(self, ranks: dict[str, int]):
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

    async def strip_task_state(self) -> list[str]:
        """Removes task-status claims from the stored episodes.

        A sentence that names a task beside an open-state phrase leaves the episode and the other
        sentences stay. An episode left with no sentence is archived. Every successor keeps its
        target's kind, attrs and source turns, and its embedding is computed before the write.

        Returns:
            One id per op: the successor for a rewritten episode and the episode id for an
            archived one.
        """
        ops = []
        for episode in await self.by_kind(["episode"]):
            sentences = [s for s in SENTENCE_END.split(episode.text.strip()) if s]
            kept = [sentence for sentence in sentences if not _task_state_claim(sentence)]
            if len(kept) < len(sentences):
                ops.append(_stripped(episode, kept))
        texts = [op.text for op in ops if op.op == "update"]
        vectors = await self._embedder.documents(texts) if texts else None
        return await self.apply(ops, "sleep_agent", CLEANUP_RUN_ID, vectors)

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
                    memory = _added(op, now)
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
                    self._touch(connection, [op.target_id], now)
                    ids.append(op.target_id)
                    self._touched(
                        expected.setdefault(op.target_id, {}),
                        target.access_count,
                        target.strength,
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

    def _touch(self, connection: sqlite3.Connection, ids: list[str], now: float):
        connection.executemany(
            "UPDATE memories SET access_count = access_count + 1, "
            "strength = MIN(strength * 2, ?), last_accessed_ts = ? WHERE id = ?",
            [(self._strength_cap, now, memory_id) for memory_id in ids],
        )

    def _touch_verified(self, connection: sqlite3.Connection, ids: list[str], now: float):
        stored = {row["id"]: row for row in require(connection, "memories", "id", ids)}
        expected: dict[str, dict[str, Any]] = {}
        for memory_id in ids:
            row = stored[memory_id]
            self._touched(
                expected.setdefault(memory_id, {}), row["access_count"], row["strength"], now
            )
        self._touch(connection, ids, now)
        _verify(connection, expected)

    def _touched(self, fields: dict[str, Any], access_count: int, strength: float, now: float):
        fields["access_count"] = fields.get("access_count", access_count) + 1
        fields["strength"] = min(fields.get("strength", strength) * 2, self._strength_cap)
        fields["last_accessed_ts"] = now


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


def _task_state_claim(sentence: str) -> bool:
    return TASK_WORD.search(sentence) is not None and OPEN_CLAIM.search(sentence) is not None


def _stripped(episode: Memory, kept: list[str]) -> MemoryOp:
    if not kept:
        return MemoryOp(
            op="archive",
            kind="episode",
            target_id=episode.id,
            text=None,
            attrs={},
            importance=None,
            confidence=None,
            scope=None,
        )
    return MemoryOp(
        op="update",
        kind="episode",
        target_id=episode.id,
        text=" ".join(kept),
        attrs={},
        importance=None,
        confidence=None,
        scope=None,
    )


def _added(op: MemoryOp, now: float) -> Memory:
    return Memory(
        id=new_id("M"),
        kind=op.kind,
        text=op.text,
        attrs=op.attrs,
        importance=op.importance,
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
):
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


def _archive(connection: sqlite3.Connection, memory_id: str, now: float):
    connection.execute(
        "UPDATE memories SET status = 'archived', valid_to = ? WHERE id = ?", (now, memory_id)
    )
    connection.execute(
        "UPDATE memory_vec SET status = 'archived' WHERE memory_id = ?", (memory_id,)
    )


def _rank_core(connection: sqlite3.Connection, ranks: dict[str, int]):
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


def _annotate(connection: sqlite3.Connection, memory_id: str, attrs: dict[str, Any]):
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


def _verify(connection: sqlite3.Connection, expected: dict[str, dict[str, Any]]):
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
