import time
from pathlib import PurePosixPath

from loguru import logger

from jarvis.config.memory_config import MemoryConfig
from jarvis.contracts import GistDraft, Memory, MemoryOp, WikiPage
from jarvis.contracts.literals import Role
from jarvis.mac.book_chapters import BookChapters
from jarvis.memory import MemoryStore
from jarvis.sdk import ClaudeGateway
from jarvis.sleep.gist_pages import GistPages
from jarvis.sleep.gist_verifier import GistVerifier
from jarvis.sleep.gist_writer import GistWriter
from jarvis.wiki import WikiReader

ROLE: Role = "sleep_light"
CONCEPT_PAGES = "*/wiki/concepts/*.md"
SOURCE_PAGES = "*/wiki/sources/*.md"
IMPORTANCE = {"concept": 0.6, "work": 0.5}
WORKER_BONUS = 0.1
MAX_IMPORTANCE = 0.8
CONFIDENCE = 0.8


class GistLightPass:
    """The light-tier job that turns what Jarvis read into verified gists.

    It takes the heartbeat gist drafts awaiting the job, oldest first, then the done worker
    tasks with ungisted sources: up to `pages_per_task` of each task's sources under
    `*/wiki/concepts/` and `*/wiki/sources/`, concept pages first, in the order the worker listed
    them. A page whose active gist was verified at the page's current hash gets an `annotate` of
    `encounters + 1` and `last_encounter_ts` with no model call. Every other page counts towards
    `gists_per_light_pass`: a heartbeat draft goes to `GistVerifier`; a task page is written by
    `GistWriter` from the page and the active concept gists it links to, then verified. A verified
    draft becomes an `add`, or an `update` of the page's earlier gist, by author `sleep_agent`
    with importance 0.6 for a concept gist and 0.5 for a work gist (plus 0.1 for a page a worker
    read, at most 0.8) and confidence 0.8; a draft that fails twice stores nothing. Pages outside
    the concept and source folders, pages removed from the wiki, and a page seen earlier in the
    same pass store nothing; each such heartbeat draft is logged with its reason as dropped and
    its tick marked. A heartbeat draft of a book chapter (`book:<asset id>#<chapter>`) is
    verified against the chapter text and stored as a work gist while `books` is set. A task is
    taken only whole, while its pages fit the remaining count.

    The vectors are computed after every Claude call; then the ops, the handled ticks'
    `gist_ingested` flags and the handled tasks' `gisted_ts` commit in one `pass_scope`. A pass
    refused by the `sleep_light` or `verifier` budget writes nothing.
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
        """Stores the gists of the pending heartbeat drafts and worker-read pages."""
        store = self._store
        ticks = await store.heartbeats.pending_gists()
        tasks = await store.tasks.ungisted_done()
        if not ticks and not tasks:
            return
        if not await self._gateway.allows(ROLE, "verifier"):
            logger.info("Light budget spent; {} drafts and {} tasks wait", len(ticks), len(tasks))
            return
        now = time.time()
        concepts = {
            (gist.attrs["wiki_section"], _slug(gist.attrs["page"])): gist
            for gist in await store.memories.by_kind(["gist"])
            if gist.attrs["level"] == "concept"
        }
        cap = self._config.gists_per_light_pass
        ops: list[MemoryOp] = []
        seen: set[str] = set()
        written = 0
        dropped = 0
        tick_ids = []
        for tick in ticks:
            if written == cap:
                break
            tick_ids.append(tick.tick_id)
            page = await self._page(tick.page)
            if page is None or page.path in seen:
                reason = "page outside the gist folders or gone" if page is None else "page seen"
                logger.warning("Gist draft of tick {} dropped: {}", tick.tick_id, reason)
                dropped += 1
                continue
            seen.add(page.path)
            gist = await store.memories.active_gist(page.path)
            if _current(gist, page):
                ops.append(_encountered(gist, now))
                continue
            written += 1
            draft = await self._verifier.verify(tick.gist, page, ROLE)
            if draft is not None:
                ops.append(_stored(draft, page, gist, f"heartbeat:{tick.tick_id}", [], now))
        task_ids = []
        for task in tasks:
            paths = _task_pages(task.sources, self._config.pages_per_task)
            pages = [
                page
                for page in [await self._page(path) for path in paths]
                if page is not None and page.path not in seen
            ]
            gists = {page.path: await store.memories.active_gist(page.path) for page in pages}
            fresh = [page for page in pages if not _current(gists[page.path], page)]
            if written + len(fresh) > cap:
                break
            written += len(fresh)
            task_ids.append(task.task_id)
            for page in pages:
                seen.add(page.path)
                gist = gists[page.path]
                if _current(gist, page):
                    ops.append(_encountered(gist, now))
                    continue
                frames = [
                    concepts[(page.section, link)]
                    for link in page.links
                    if (page.section, link) in concepts
                ]
                draft = await self._writer.write(page, frames, ROLE)
                draft = await self._verifier.verify(draft, page, ROLE)
                if draft is None:
                    continue
                turn_ids = [] if task.origin_turn_id is None else [task.origin_turn_id]
                op = _stored(draft, page, gist, f"worker:{task.task_id}", turn_ids, now)
                ops.append(op)
                if page.level == "concept":
                    concepts[(page.section, _slug(page.path))] = _pending(op, now)
        texts = [op.text for op in ops if op.op in ("add", "update")]
        vectors = await store.embedder.documents(texts) if texts else None
        run_id = f"gist-light-{int(now)}"
        async with store.pass_scope(None, None) as scope:
            if ops:
                await scope.apply(ops, "sleep_agent", run_id, vectors)
            await scope.mark_gists_ingested(tick_ids)
            for task_id in task_ids:
                await scope.mark_task_gisted(task_id)
        logger.info(
            "Light gist pass {}: {} gists stored, {} encounters, {} drafts ({} dropped), {} tasks",
            run_id,
            len(texts),
            len(ops) - len(texts),
            len(tick_ids),
            dropped,
            len(task_ids),
        )

    async def _page(self, path: str) -> WikiPage | None:
        page = await self._pages.page(path)
        if page is not None and page.level == "other":
            logger.info("Gist page {} lies outside the concept and source folders", path)
            return None
        return page


def _task_pages(sources: list[str], n: int) -> list[str]:
    wiki = [
        source
        for source in sources
        if "://" not in source and not source.startswith("/") and source.endswith(".md")
    ]
    concepts = [source for source in wiki if PurePosixPath(source).match(CONCEPT_PAGES)]
    works = [source for source in wiki if PurePosixPath(source).match(SOURCE_PAGES)]
    return list(dict.fromkeys([*concepts, *works]))[:n]


def _current(gist: Memory | None, page: WikiPage) -> bool:
    return gist is not None and gist.attrs.get("verified_sha256") == page.sha256


def _encountered(gist: Memory, now: float) -> MemoryOp:
    return MemoryOp(
        op="annotate",
        kind="gist",
        target_id=gist.id,
        text=None,
        attrs={"encounters": gist.attrs.get("encounters", 0) + 1, "last_encounter_ts": now},
        importance=None,
        confidence=None,
        scope=None,
    )


def _stored(
    draft: GistDraft,
    page: WikiPage,
    previous: Memory | None,
    origin: str,
    source_turn_ids: list[str],
    now: float,
) -> MemoryOp:
    level = "concept" if page.level == "concept" else "work"
    importance = IMPORTANCE[level]
    if origin.startswith("worker:"):
        importance = min(importance + WORKER_BONUS, MAX_IMPORTANCE)
    if previous is not None:
        importance = max(importance, previous.importance)
    return MemoryOp(
        op="add" if previous is None else "update",
        kind="gist",
        target_id=None if previous is None else previous.id,
        text=draft.text,
        attrs={
            "level": level,
            "page": page.path,
            "wiki_section": page.section,
            "title": page.title,
            "authors": page.authors,
            "year": page.year,
            "concept_slugs": draft.concept_slugs,
            "cues": draft.cues,
            "relation": draft.relation,
            "origin": origin,
            "source": "worker" if origin.startswith("worker:") else "heartbeat",
            "page_sha256": page.sha256,
            "verified_sha256": page.sha256,
            "verified_ts": now,
            "verify_failures": 0,
            "encounters": 1 if previous is None else previous.attrs.get("encounters", 0) + 1,
            "last_encounter_ts": now,
            "next_review_ts": None,
        },
        importance=importance,
        confidence=CONFIDENCE,
        source_turn_ids=source_turn_ids,
        scope=None,
    )


def _pending(op: MemoryOp, now: float) -> Memory:
    return Memory(
        id=op.attrs["page"],
        kind="gist",
        text=op.text,
        attrs=op.attrs,
        importance=op.importance,
        last_accessed_ts=now,
        created_ts=now,
        valid_from=now,
        valid_to=None,
        supersedes_id=None,
        confidence=CONFIDENCE,
        status="active",
        source_turn_ids=op.source_turn_ids,
        scope=None,
    )


def _slug(path: str) -> str:
    return PurePosixPath(path).stem
