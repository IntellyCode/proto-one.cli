import asyncio
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from claude_agent_sdk import create_sdk_mcp_server
from loguru import logger
from pydantic import BaseModel

from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.contracts import FileEntry, FoundFiles, PredictionDraft, SignalLine, WikiPage
from jarvis.heartbeat.heartbeat_outcome import HeartbeatOutcome
from jarvis.heartbeat.read_choice import ReadChoice
from jarvis.heartbeat.read_start import ReadStart
from jarvis.heartbeat.wiki_read import WikiRead
from jarvis.heartbeat.wiki_topics import WikiTopics
from jarvis.mac.book_chapters import PREFIX, BookChapters
from jarvis.mac.book_pick import BookPick
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.places.file_search import FileSearch
from jarvis.places.file_search_tools import FileSearchTools
from jarvis.sdk.claude_gateway import ClaudeGateway
from jarvis.sdk.json_reply import JsonReply
from jarvis.sdk.read_tools import READ_TOOLS
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.signals.signal_renderer import SignalRenderer
from jarvis.wiki import WikiReader

SENTINEL = "QUIET"
BOOKS_TOPIC = "books"
QUIET = HeartbeatOutcome(
    outcome="quiet",
    summary="",
    question=None,
    worth_saying=False,
    importance=0,
    instruction=None,
    gist=None,
    grade=None,
    appraisal=None,
)


class WikiReadTick:
    """Runs one heartbeat read in a fresh Sonnet session over the root.

    The session runs at effort low on `heartbeat_wiki.md` with the root as `cwd`, `Read`,
    `Glob` and `Grep` over it, `find_files` and `list_folder` over the file search, the deny
    rules of `WorkerPolicy`, the USD cap and `max_turns` turns per query. Three queries make the
    tick. The first gives the files the owner opened within `recent_days` days, the root's
    listing, the pages whose memory is due for review and Jarvis's concerns, with the steer's
    idea and starting file for a steered read, and returns a `ReadChoice`; a choice outside the
    files the session may read ends the tick as a failed read. The second gives the chosen
    page's title, stable topic and front matter, read by `WikiReader`, and returns a
    `PredictionDraft`. The third asks for the read and returns a `HeartbeatOutcome`; a reply of
    the bare sentinel `QUIET` is the quiet outcome `QUIET`, and a steered read asks for
    `on_subject`.

    Each reply is the query's final text, falling back to all its assistant text, and a JSON
    object inside prose or a code fence parses. Every failure is logged with the query's stop
    reason, and the unparsed reply at DEBUG, and ends the tick as a failed read.

    With `books`, the first message also lists the chapters `BookChapters.candidates` offers
    from the owner's Apple Books library, up to `find_files_top`. A choice of a chapter id
    (`book:<asset id>#<chapter>`) among the offered ids or the steer's start is read through
    `BookChapters.page`, its topic is `books`, and the third message carries the chapter text. A
    library that fails to list offers no chapters.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        config: HeartbeatConfig,
        reader: WikiReader,
        prompts: PromptLibrary,
        concerns: Callable[[], Awaitable[str]],
        wiki_dir: Path,
        topics: WikiTopics,
        policy: WorkerPolicy,
        search: FileSearch,
        memories: MemoryRepository,
        books: BookChapters | None = None,
    ) -> None:
        self._gateway = gateway
        self._config = config
        self._reader = reader
        self._prompts = prompts
        self._concerns = concerns
        self._wiki_dir = wiki_dir
        self._topics = topics
        self._policy = policy
        self._settings = policy.write("read", writes=False)
        self._search = search
        self._memories = memories
        self._books = books
        self._tools = FileSearchTools(search, [wiki_dir]).tools

    async def run(
        self, start: ReadStart, tick_id: str
    ) -> tuple[WikiRead | None, float | None]:
        """Chooses a file, predicts what it says, then reads it.

        Args:
            start: A steer's starting page and the steer for a steered read, or neither for a
                read whose model chooses.
            tick_id: The tick, which the session's runs are metered under.

        Returns:
            The read, or None for a failed read, and the session's USD cost so far: the
            cumulative `total_cost_usd` of its latest query, or None before any query returned.
        """
        cost = None
        try:
            concerns = await self._concerns()
            recent = await self._search.recent()
            listing = await self._search.listing(self._wiki_dir)
            due = [
                gist.attrs["page"] for gist in await self._memories.gists_due(time.time())
            ][: self._config.find_files_top]
            offered = await self._offered()
            session = await self._gateway.open(
                "heartbeat",
                "low",
                tick_id,
                system_prompt=self._prompts.file("heartbeat_wiki"),
                cwd=self._wiki_dir,
                tools=READ_TOOLS,
                read_roots=[self._wiki_dir],
                deny=self._policy.deny(),
                settings=self._settings,
                loop_guard=True,
                max_budget_usd=self._config.max_budget_usd,
                worker_mcp=create_sdk_mcp_server("jarvis", tools=self._tools),
                mcp_tools=["find_files", "list_folder"],
                max_turns=self._config.max_turns,
            )
            try:
                text, result = await session.text(
                    _choose_prompt(start, concerns, recent, listing, due, offered, self._wiki_dir)
                )
                cost = _cost(result, cost)
                choice = _parsed(text, result, ReadChoice, tick_id, "choice")
                if choice is None:
                    return None, cost
                wiki_page = await self._page(choice.path, start, offered)
                if wiki_page is None:
                    logger.warning(
                        "Heartbeat tick {} chose {}, outside the files it may read",
                        tick_id,
                        choice.path,
                    )
                    return None, cost
                topic = await self._topic(wiki_page)
                text, result = await session.text(_predict_prompt(wiki_page, concerns, topic))
                cost = _cost(result, cost)
                prediction = _parsed(text, result, PredictionDraft, tick_id, "prediction")
                if prediction is None:
                    return None, cost
                prediction = prediction.model_copy(update={"topic": topic})
                interest = None if start.steer is None else start.steer.subject
                text, result = await session.text(_read_prompt(wiki_page, tick_id, interest))
                cost = _cost(result, cost)
                if _reply(text, result).strip().strip("`").strip().rstrip(".") == SENTINEL:
                    outcome = QUIET
                else:
                    outcome = _parsed(text, result, HeartbeatOutcome, tick_id, "read")
            finally:
                await session.close()
        except Exception:
            logger.exception("Wiki read tick {} failed", tick_id)
            return None, cost
        if outcome is None:
            return None, cost
        return WikiRead(page=wiki_page, prediction=prediction, outcome=outcome), cost

    async def _offered(self) -> list[BookPick]:
        if self._books is None:
            return []
        try:
            return await self._books.candidates(set(), self._config.find_files_top)
        except (ValueError, RuntimeError, OSError) as error:
            logger.warning("Heartbeat offers no books: {}", error)
            return []

    async def _page(self, path: str, start: ReadStart, offered: list[BookPick]) -> WikiPage | None:
        """Returns the page `path` names when the session may read it, or None."""
        if path.startswith(PREFIX):
            ids = {pick.id for pick in offered}
            if self._books is None or path not in ids | {str(start.page)}:
                return None
            return await self._books.page(path)
        page = await self._chosen(Path(path))
        if page is None:
            return None
        return await asyncio.to_thread(self._reader.read, page.as_posix())

    async def _topic(self, page: WikiPage) -> str:
        if page.level == "book":
            return BOOKS_TOPIC
        return await self._topics.topic_for(page.path) or page.title

    async def _chosen(self, path: Path) -> Path | None:
        """Returns `path` relative to the root when the session may read it, or None."""
        if not path.is_absolute() or not await self._search.holds(path):
            return None
        if not await asyncio.to_thread(path.is_file):
            return None
        return path.relative_to(self._wiki_dir)


def _reply(text: str, result: RunResult) -> str:
    return result.result or text


def _cost(result: RunResult, cost: float | None) -> float | None:
    return cost if result.cost_usd is None else result.cost_usd


def _parsed[T: BaseModel](
    text: str, result: RunResult, model: type[T], tick_id: str, step: str
) -> T | None:
    reply = _reply(text, result)
    try:
        return JsonReply.parse(reply, model)
    except ValueError as error:
        logger.warning(
            "Wiki read tick {} {} reply failed to parse (stop {}, error {}, turns {}): {}",
            tick_id,
            step,
            result.stop_reason,
            result.is_error,
            result.num_turns,
            type(error).__name__,
        )
        logger.debug("Wiki read tick {} {} unparsed reply: {!r}", tick_id, step, reply)
        return None


def _choose_prompt(
    start: ReadStart,
    concerns: str,
    recent: FoundFiles,
    listing: FoundFiles,
    due: list[str],
    books: list[BookPick],
    root: Path,
) -> str:
    lines = [
        SignalLine(
            tag="Context",
            label=None,
            text="Step 1. Look around and choose one file to read, then reply with the choice "
            "JSON object alone.",
        )
    ]
    if start.page is not None:
        origin = start.page if start.page.as_posix().startswith(PREFIX) else root / start.page
        lines.append(
            SignalLine(
                tag="Context",
                label=None,
                text=f"This read follows the owner's interest in: {start.steer.subject}. "
                f"Start from {origin}: read it, or browse from it to what serves the "
                "interest better.",
            )
        )
    lines += [
        SignalLine(tag="Context", label=None, text=f"My concerns:\n{concerns}"),
        SignalLine(
            tag="Context",
            label=None,
            text=_heading(
                f"Opened lately ({recent.total} in all, newest first):",
                [_opened_line(entry) for entry in recent.entries],
            ),
        ),
        SignalLine(
            tag="Context",
            label=None,
            text=_heading(
                f"The folder {root} ({listing.total} entries, newest first):",
                [_entry_line(entry) for entry in listing.entries],
            ),
        ),
    ]
    if books:
        lines.append(
            SignalLine(
                tag="Context",
                label=None,
                text=_heading(
                    "Books in the owner's Apple Books library, one chapter each; reply with the "
                    "id to read it:",
                    [
                        f"{pick.id} | «{pick.title}» by {pick.author} | {pick.place} | "
                        f"{round(pick.progress * 100)}% read"
                        for pick in books
                    ],
                ),
            )
        )
    if due:
        lines.append(
            SignalLine(
                tag="Context",
                label=None,
                text=_heading(
                    "Pages whose memory is due for a fresh look:",
                    [str(root / page) for page in due],
                ),
            )
        )
    return SignalRenderer().render(lines)


def _heading(header: str, lines: list[str]) -> str:
    return f"{header}\n" + ("\n".join(lines) if lines else "none")


def _entry_line(entry: FileEntry) -> str:
    return f"{entry.path}{'/' if entry.kind == 'folder' else ''}"


def _opened_line(entry: FileEntry) -> str:
    when = entry.opened if entry.opened is not None else entry.modified
    return f"{_entry_line(entry)} | opened {_date(when)}"


def _date(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def _predict_prompt(page: WikiPage, concerns: str, topic: str) -> str:
    return SignalRenderer().render(
        [
            SignalLine(
                tag="Context",
                label=None,
                text="Step 2, before reading the page in full. Reply with the prediction JSON "
                "object alone.\n"
                f"Page: {page.path}\nTitle: {page.title}\nCategory: {topic}\n"
                f"Authors: {'; '.join(page.authors) or 'none'}\n"
                f"Year: {page.year or 'none'}\nTags: {', '.join(page.tags) or 'none'}",
            ),
            SignalLine(tag="Context", label=None, text=f"My concerns:\n{concerns}"),
        ]
    )


def _read_prompt(page: WikiPage, tick_id: str, interest: str | None) -> str:
    if page.level == "book":
        text = (
            f"Step 3. Here is {page.title}, the text of {page.path}:\n\n{page.text}\n\n"
            "Reply with the read JSON object alone. "
        )
    else:
        text = f"Step 3. Read {page.path} now, then reply with the read JSON object alone. "
    text += f"The id of this read is {tick_id}; the grade's prediction_id carries it."
    if interest is not None:
        text += (
            f"\nThis read follows the owner's interest in: {interest}. Set on_subject to true "
            "when the page bears on that interest, and to false when it bears on other things."
        )
    return SignalRenderer().render([SignalLine(tag="Context", label=None, text=text)])
