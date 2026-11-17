import re
import time
from pathlib import PurePosixPath

from loguru import logger

from jarvis.config.memory_config import MemoryConfig
from jarvis.contracts import GistDraft, Memory, MemoryOp, WikiPage
from jarvis.contracts.literals import Role
from jarvis.mac.book_chapters import BookChapters
from jarvis.memory import MemoryStore, scoring
from jarvis.sdk import ClaudeGateway
from jarvis.sleep.gist_pages import GistPages
from jarvis.sleep.gist_verifier import GistVerifier
from jarvis.sleep.gist_writer import GistWriter
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.wiki import WikiReader

ROLE: Role = "sleep_agent"
USES_KEY = "sleep.gist_uses_through_ts"
REVISE_AFTER = 3
CORRECTIONS = frozenset({"challenge", "repair_request"})
DAY_S = 86_400.0


class GistLongPass:
    """The long-tier job that keeps gists true to their pages, spaced and within their caps.

    One run, over the active gists:

    1. `reverify` checks each gist whose page hash differs from `verified_sha256`.
    2. A concept gist with `REVISE_AFTER` or more work gists of its section naming its slug in
       `concept_slugs`, created after it, is revised by `GistWriter.revise`. The revision keeps
       every sentence of the gist; the revise prompt guides the sentences it adds. It passes
       `GistVerifier` against the concept page and becomes an `update`.
    3. Each gist injected into an assistant turn after `kv[USES_KEY]` whose next user turn
       carries no `challenge` or `repair_request` signal gets `next_review_ts` at the turn's
       start plus `review_days[access_count - 1]` days, the last entry from then on.
    4. Above `concept_gist_cap` concept or `work_gist_cap` work gists, the gists of that level
       with the lowest `retrievability x importance`, then `access_count`, are archived.

    A gist of a book chapter is checked against the chapter text while `books` is set and keeps
    its digest while it is None or Books is busy.

    A gist changes at most once per run, in the first step that touches it. The vectors are
    computed after every Claude call; then the ops and the new `kv[USES_KEY]` commit in one
    `pass_scope` under author `sleep_agent`. A run refused by the `sleep_agent` or `verifier`
    budget writes nothing.
    """

    def __init__(
        self,
        store: MemoryStore,
        reader: WikiReader,
        writer: GistWriter,
        verifier: GistVerifier,
        gateway: ClaudeGateway,
        config: MemoryConfig,
        books: BookChapters | None = None,
    ) -> None:
        self._store = store
        self._pages = GistPages(reader, books)
        self._writer = writer
        self._verifier = verifier
        self._gateway = gateway
        self._config = config

    async def run(self) -> None:
        """Re-verifies, revises, schedules and caps the active gists."""
        store = self._store
        gists = await store.memories.by_kind(["gist"])
        if not gists:
            return
        if not await self._gateway.allows(ROLE, "verifier"):
            logger.info("Long gist pass held by the budget")
            return
        now = time.time()
        changed = [
            gist for gist in gists if await self._digest(gist) != gist.attrs["verified_sha256"]
        ]
        ops = await self.reverify(changed)
        for concept in gists:
            if concept.attrs["level"] == "concept" and concept.id not in _targets(ops):
                op = await self._revised(concept, gists, now)
                if op is not None:
                    ops.append(op)
        through, reviews = await self._reviews(gists)
        ops += [op for op in reviews if op.target_id not in _targets(ops)]
        ops += self._capped(gists, ops, now)
        texts = [op.text for op in ops if op.op in ("add", "update")]
        vectors = await store.embedder.documents(texts) if texts else None
        run_id = f"gist-long-{int(now)}"
        async with store.pass_scope(None, None, kv={USES_KEY: str(through)}) as scope:
            if ops:
                await scope.apply(ops, ROLE, run_id, vectors)
        logger.info("Long gist pass {}: {} ops on {} gists", run_id, len(ops), len(gists))

    async def reverify(self, gists: list[Memory]) -> list[MemoryOp]:
        """Checks each gist against its page as it stands and returns the resulting ops.

        A gist whose page is gone is archived (`page_removed`); one the verifier rejects twice
        is archived (`unverified`); one kept as written gets an `annotate` of `verified_sha256`,
        `verified_ts` and `page_sha256`; one rewritten gets an `update` with the new text.

        Args:
            gists: The gists to check.

        Returns:
            One op per gist.
        """
        ops = []
        for gist in gists:
            path = gist.attrs["page"]
            page = await self._page(path)
            if page is None:
                logger.info("Gist {} archived: page_removed ({})", gist.id, path)
                ops.append(_archived(gist))
                continue
            draft = _draft(gist)
            verified = await self._verifier.verify(draft, page, ROLE)
            now = time.time()
            if verified is None:
                logger.info("Gist {} archived: unverified ({})", gist.id, path)
                ops.append(_archived(gist))
            elif verified == draft:
                ops.append(_annotated(gist, page, now))
            else:
                ops.append(_rewritten(gist, verified, page, now))
        return ops

    async def _revised(self, concept: Memory, gists: list[Memory], now: float) -> MemoryOp | None:
        slug = PurePosixPath(concept.attrs["page"]).stem
        works = [
            gist
            for gist in gists
            if gist.attrs["level"] == "work"
            and gist.attrs["wiki_section"] == concept.attrs["wiki_section"]
            and slug in gist.attrs["concept_slugs"]
            and gist.created_ts > concept.created_ts
        ]
        if len(works) < REVISE_AFTER:
            return None
        page = await self._page(concept.attrs["page"])
        if page is None:
            return None
        revised = await self._writer.revise(concept, page, works, ROLE)
        if not _keeps(concept.text, revised.text):
            logger.info("Revision of concept gist {} drops a sentence; kept as is", concept.id)
            return None
        verified = await self._verifier.verify(revised, page, ROLE)
        if verified is None or not _keeps(concept.text, verified.text):
            logger.info("Revision of concept gist {} fails its check; kept as is", concept.id)
            return None
        return _rewritten(concept, verified, page, now)

    async def _reviews(self, active: list[Memory]) -> tuple[float, list[MemoryOp]]:
        store = self._store
        through = float(await store.kv.get(USES_KEY) or 0.0)
        turns = [
            *await store.turns.since(through, "voice", "assistant"),
            *await store.turns.since(through, "text", "assistant"),
        ]
        gists = {gist.id: gist for gist in active}
        used: dict[str, float] = {}
        conversations = {}
        for turn in sorted(turns, key=lambda turn: turn.t_start):
            through = max(through, turn.t_start)
            ids = [memory_id for memory_id in turn.injected_ids if memory_id in gists]
            if not ids:
                continue
            if turn.conversation_id not in conversations:
                conversations[turn.conversation_id] = await store.turns.on_record(
                    turn.conversation_id
                )
            replies = [
                later
                for later in conversations[turn.conversation_id]
                if later.speaker == "user" and later.t_start > turn.t_start
            ]
            if replies:
                signals = await store.personality.signals([replies[0].turn_id])
                if any(signal.signal in CORRECTIONS for signal in signals):
                    continue
            for memory_id in ids:
                used[memory_id] = turn.t_start
        days = self._config.review_days
        ops = []
        for memory_id, ts in used.items():
            gist = gists[memory_id]
            interval = days[min(max(gist.access_count, 1), len(days)) - 1]
            ops.append(_annotate(gist, {"next_review_ts": ts + interval * DAY_S}))
        return through, ops

    def _capped(self, gists: list[Memory], ops: list[MemoryOp], now: float) -> list[MemoryOp]:
        config = self._config
        archived = {op.target_id for op in ops if op.op == "archive"}
        capped = []
        for level, cap in (("concept", config.concept_gist_cap), ("work", config.work_gist_cap)):
            pool = [
                gist for gist in gists if gist.attrs["level"] == level and gist.id not in archived
            ]
            if len(pool) <= cap:
                continue
            candidates = sorted(
                (gist for gist in pool if gist.id not in _targets(ops)),
                key=lambda gist: (self._worth(gist, now), gist.access_count),
            )
            for gist in candidates[: len(pool) - cap]:
                logger.info("Gist {} archived: over the {} cap of {}", gist.id, level, cap)
                capped.append(_archived(gist))
        return capped

    def _worth(self, gist: Memory, now: float) -> float:
        return scoring.retrievability(
            (now - gist.last_accessed_ts) / 86400, gist.strength
        ) * (gist.importance)

    async def _digest(self, gist: Memory) -> str | None:
        return await self._pages.digest(gist.attrs["page"], gist.attrs["verified_sha256"])

    async def _page(self, path: str) -> WikiPage | None:
        return await self._pages.page(path)


def _targets(ops: list[MemoryOp]) -> set[str | None]:
    return {op.target_id for op in ops}


def _keeps(old: str, new: str) -> bool:
    before = [_plain(sentence) for sentence in SentenceCheck.split(old)]
    after = [_plain(sentence) for sentence in SentenceCheck.split(new)]
    return set(before) <= set(after)


def _plain(sentence: str) -> str:
    return re.sub(r"\s+", " ", sentence).strip()


def _origin_source(gist: Memory) -> str:
    origin = gist.attrs.get("origin", "")
    return "worker" if isinstance(origin, str) and origin.startswith("worker:") else "heartbeat"


def _draft(gist: Memory) -> GistDraft:
    return GistDraft(
        text=gist.text,
        cues=gist.attrs["cues"],
        relation=gist.attrs["relation"],
        concept_slugs=gist.attrs["concept_slugs"],
    )


def _annotate(gist: Memory, attrs: dict) -> MemoryOp:
    return MemoryOp(
        op="annotate",
        kind="gist",
        target_id=gist.id,
        text=None,
        attrs=attrs,
        importance=None,
        confidence=None,
        scope=None,
    )


def _annotated(gist: Memory, page: WikiPage, now: float) -> MemoryOp:
    return _annotate(
        gist, {"verified_sha256": page.sha256, "verified_ts": now, "page_sha256": page.sha256}
    )


def _archived(gist: Memory) -> MemoryOp:
    return MemoryOp(
        op="archive",
        kind="gist",
        target_id=gist.id,
        text=None,
        importance=None,
        confidence=None,
        scope=None,
    )


def _rewritten(gist: Memory, draft: GistDraft, page: WikiPage, now: float) -> MemoryOp:
    return MemoryOp(
        op="update",
        kind="gist",
        target_id=gist.id,
        text=draft.text,
        attrs={
            "title": page.title,
            "authors": page.authors,
            "year": page.year,
            "concept_slugs": draft.concept_slugs,
            "cues": draft.cues,
            "relation": draft.relation,
            "source": gist.attrs.get("source") or _origin_source(gist),
            "page_sha256": page.sha256,
            "verified_sha256": page.sha256,
            "verified_ts": now,
        },
        importance=None,
        confidence=None,
        scope=None,
    )
