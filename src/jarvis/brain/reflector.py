import asyncio
import datetime
import re
from pathlib import Path

from loguru import logger

from jarvis.config.memory_file_config import MemoryFileConfig
from jarvis.contracts import ExchangeSummary, Intention, TurnRecord
from jarvis.ids import new_id
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.exchange_log import ExchangeLog
from jarvis.memory.kv_store import KvStore
from jarvis.memory.memory_edits import MemoryEdits
from jarvis.memory.memory_folder import MEMORY, SKILL, MemoryFolder
from jarvis.memory.thread_folder import THREADS, Thread, ThreadFolder
from jarvis.memory.turn_log import TurnLog
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.standing_sections import DEFAULTS_HEADING
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.usage_paused_error import UsagePausedError

ROLE = "memory"
JOB = "reflector"
LAST_TS = "memory_pass.last_ts"
EXCHANGE_CURSOR = "memory_pass.exchange_id"
NOTHING_NEW = "NOTHING NEW"
TEMPLATE = "skill-template"
THINKING = "landau-thinking"
SYSTEM_SKILLS = (THINKING, TEMPLATE)
OVERRIDES = "[Overrides:"
INTENTIONS = "intentions/"
HELD_INTENTION = "memory_pass.intention."
DUE = re.compile(r"due: (\d{4}-\d{2}-\d{2} \d{2}:\d{2})")
TOOL_SUMMARY = "{tool_summary}"
FIXED = (
    "The character, the responder brief and the default preferences below are fixed: "
    "you only read them."
)
CLOSE = "close "
OPEN_QUESTIONS = re.compile(r"^## Open questions\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
FILE = re.compile(
    r"^=== (?P<close>close )?(?P<path>\S+)(?: summary: (?P<summary>.+?))?"
    r"(?: instructed: (?P<instructed>.+?))?[ \t]*$",
    re.MULTILINE,
)


class Reflector:
    """Keeps the memory folder and the threads current from the turns since the last run.

    `start` runs the reflector in the background, at each handover and at a normal start; `close`
    waits for the running runs and runs a last one, within `shutdown_timeout_s` seconds, a
    guard against a hung connection. Runs take turns one at a time. Each run is one query in a
    fresh session with no tools, effort medium and a cap of `budget_usd`, in
    `<run_dir>/memory/`. Its system prompt holds `reflector.md` followed by the whole text of
    the bundled `landau-thinking` and `skill-template` skills. Its message holds today's date,
    the fixed texts the reflector only reads (the character essay, the responder brief rendered
    as System 1 renders it, with the `{tool_summary}` line dropped, and the default preferences),
    the memory file, the skills the reflector owns, every thread whole, the names of the owner's
    other skills with the whole text of each one a user turn names, and the earliest
    `max_turns` kept turns after the stored `memory_pass.last_ts`, one speaker line each led by
    its time, each followed by the exchange summaries stamped before the next turn. The exchange
    summaries are those stored after the row id `memory_pass.exchange_id`; the message holds each
    once, and a stored result moves that row id to the last summary it read.

    The message also holds a `# Review today` section: each open thread's slug, the date its
    file last changed and its Open questions, which every run reviews whatever its turns hold.

    The reply is `NOTHING NEW` or one `=== <path>` block per changed file. A block
    `=== close threads/open/<slug>.md` holds one sentence, the reason an open thread closes; code
    appends it, led by today's date, to the thread's Where it stands and moves the thread to
    `closed/`, leaving the rest of the thread as it is. A block of
    `MemoryEdits` operations edits `MEMORY.md`, an existing skill or an existing thread, and a
    block of plain text is the whole file, as a new skill is. A thread path is
    `threads/<folder>/<slug>.md`: a plain-text block is the whole thread, which it creates or
    revises and stores in `<folder>`, and an operations block edits the thread of that slug
    wherever it is and stores it in `<folder>`. An operations block on an absent thread is skipped
    with a warning. A skill's path line carries `summary: <one line>`, the message of the skill's
    git commit. An edit to a skill the reflector does not own carries `instructed: <the owner's
    words>` on its path line, and counts as instructed when those words name the skill and stand
    in a user turn of the run, letter case aside. A memory file over `max_chars` is refused with
    a warning and its turns wait for the next run. `MemoryFolder.write` stores the memory and
    skill files, `ThreadFolder` stores the threads, and a stored result moves
    `memory_pass.last_ts` to the last turn it read; a failed run logs and leaves its turns for
    the next.

    Args:
        gateway: The Claude gateway.
        prompts: The prompt library.
        turns: The turn log.
        exchanges: The exchange log of the tool-call summaries.
        kv: The key-value store that holds `memory_pass.last_ts`.
        folder: The memory folder.
        threads: The threads folder.
        intentions: The store of the timed intentions a reply holds.
        config: The `memory_file` section.
        owner: The owner's name, the label of user turns.
        name: The assistant's name, the label of assistant turns.
        character: The character of the preset, the essay the message holds.
        plugin: The bundled plugin root that holds `landau-thinking` and `skill-template`.
        defaults: The shipped default preferences file, read into each message.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        turns: TurnLog,
        exchanges: ExchangeLog,
        kv: KvStore,
        folder: MemoryFolder,
        threads: ThreadFolder,
        intentions: IntentionStore,
        config: MemoryFileConfig,
        owner: OwnerName,
        name: str,
        character: CoreCharacter,
        plugin: Path,
        defaults: Path,
    ):
        self._gateway = gateway
        self._prompts = prompts
        self._turns = turns
        self._exchanges = exchanges
        self._kv = kv
        self._folder = folder
        self._threads = threads
        self._intentions = intentions
        self._config = config
        self._owner = owner
        self._name = name
        self._character = character
        self._plugin = plugin
        self._defaults = defaults
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()

    def start(self) -> asyncio.Task[None] | None:
        """Starts one run in the background when the pass is enabled, and returns its task."""
        if not self._config.enabled:
            return None
        task = asyncio.create_task(self.run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def close(self):
        """Waits for the background runs, then runs once more, within `shutdown_timeout_s`.

        A pass cut short at the timeout logs, and its turns wait for the next start.
        """
        if not self._config.enabled:
            return
        try:
            await asyncio.wait_for(self._last(), self._config.shutdown_timeout_s)
        except TimeoutError:
            logger.warning(
                "Reflector cut short after {} s; the next start catches up",
                self._config.shutdown_timeout_s,
            )

    async def _last(self):
        await asyncio.gather(*list(self._tasks), return_exceptions=True)
        await self.run()

    async def run(self):
        """Folds the turns since the last run into the memory folder."""
        async with self._lock:
            try:
                await self._fold()
            except UsagePausedError:
                logger.warning("Reflector waits: usage paused")
            except Exception:
                logger.exception("Reflector failed; its turns wait for the next run")

    async def _fold(self):
        since = float(await self._kv.get(LAST_TS) or 0.0)
        turns = await self._turns.earliest_after(since, self._config.max_turns)
        if not turns:
            return
        rows = await self._exchanges.after(int(await self._kv.get(EXCHANGE_CURSOR) or 0))
        self._folder.record_owner_edits()
        files, quotes, summaries = await self._ask(
            await self._message(turns, [summary for _, summary in rows])
        )
        closes = {
            path.removeprefix(CLOSE): text for path, text in files.items() if path.startswith(CLOSE)
        }
        files = {path: text for path, text in files.items() if not path.startswith(CLOSE)}
        blocks = {path: text for path, text in files.items() if path.startswith(THREADS)}
        for path in blocks | closes:
            ThreadFolder.address(path)
        holds = {path: text for path, text in files.items() if path.startswith(INTENTIONS)}
        files = self._applied(
            {path: text for path, text in files.items() if path not in blocks | holds}
        )
        if (excess := self._folder.excess(files.get(MEMORY, ""))) is not None:
            logger.warning("Reflector result refused: the memory file {}; its turns wait", excess)
            return
        said = [turn.text.lower() for turn in turns if turn.speaker == "user"]
        instructed = {
            slug
            for path, quote in quotes.items()
            if (skill := SKILL.match(path))
            and _names(quote.lower(), slug := skill[1])
            and any(quote.lower() in text for text in said)
        }
        refused = self._folder.write(files, instructed, summaries)
        threads = (
            self._write_threads(blocks) + self._close_threads(closes) + await self._hold(holds)
        )
        await self._kv.set(LAST_TS, repr(turns[-1].t_start))
        if rows:
            await self._kv.set(EXCHANGE_CURSOR, str(rows[-1][0]))
        written = [path for path in files if path not in refused] + threads
        logger.info(
            "Reflector read {} turns and wrote {}", len(turns), ", ".join(written) or "nothing"
        )
        shut = {path.replace("/open/", "/closed/"): reason for path, reason in closes.items()}
        chars = {**files, **blocks, **holds, **shut}
        logger.debug(
            "Reflector sections: turns={} sections={!r} chars={}",
            len(turns),
            written,
            sum(len(chars[path]) for path in written),
        )
        logger.debug("Reflector overrides={}", self._folder.memory().count(OVERRIDES))

    async def _hold(self, blocks: dict[str, str]) -> list[str]:
        """Stores each timed intention block as an open clock intention; returns the paths stored.

        A block holds `due: <local time>` on its first line, as `YYYY-MM-DD HH:MM`, and the words
        Jarvis says at that time after it. A block whose first line does not parse is skipped
        with a warning. A thread slug holds one open intention: a block for a slug closes the
        open intention the slug held before as dropped.
        """
        written = []
        for path, block in blocks.items():
            due, _, text = block.partition("\n")
            moment = DUE.fullmatch(due.strip())
            if moment is None:
                logger.warning("Reflector skips intention {}: its due line is not a time", path)
                continue
            slug = path.removeprefix(INTENTIONS).removesuffix(".md")
            if previous := await self._kv.get(HELD_INTENTION + slug):
                await self._intentions.close(
                    previous, "dropped", datetime.datetime.now().timestamp()
                )
            intention_id = new_id("I")
            await self._kv.set(HELD_INTENTION + slug, intention_id)
            await self._intentions.add(
                Intention(
                    intention_id=intention_id,
                    text=text.strip(),
                    trigger="clock",
                    due_ts=datetime.datetime.strptime(moment[1], "%Y-%m-%d %H:%M").timestamp(),
                    cue=None,
                    status="open",
                    created_ts=datetime.datetime.now().timestamp(),
                )
            )
            written.append(path)
        return written

    def _write_threads(self, blocks: dict[str, str]) -> list[str]:
        """Writes each thread block and returns the paths written.

        A block of plain text is the whole thread: it creates the thread, or replaces the thread
        of its slug in the block's folder. A block of operations applies to the thread's current
        text, and the result replaces the thread in the block's folder; an absent thread logs a
        warning.
        """
        written = []
        for path, block in blocks.items():
            folder, slug = ThreadFolder.address(path)
            if not MemoryEdits.holds(block):
                if not self._threads.create(folder, slug, block):
                    self._threads.replace(slug, folder, block)
                written.append(path)
                continue
            current = self._threads.thread(slug)
            if current is None:
                logger.warning("Reflector skips edits to thread {}: it is absent", slug)
                continue
            self._threads.replace(slug, folder, MemoryEdits.apply(current.text, block, path))
            written.append(path)
        return written

    def _close_threads(self, closes: dict[str, str]) -> list[str]:
        """Closes each open thread of `closes` with its reason and returns the paths written.

        The reason, led by today's date, is appended to the thread's Where it stands, and the
        thread moves to `closed/`. A thread that is absent, already closed or without a Where it
        stands section logs a warning and stays as it is.
        """
        written = []
        for path, reason in closes.items():
            _, slug = ThreadFolder.address(path)
            thread = self._threads.thread(slug)
            if thread is None or thread.folder != "open":
                logger.warning("Reflector skips closing thread {}: it is not open", slug)
                continue
            today = datetime.date.today().isoformat()
            line = f"Closed in review on {today}: {' '.join(reason.split())}"
            edit = f"--- append ## Where it stands\n{line}"
            text = MemoryEdits.apply(thread.text, edit, path)
            if text == thread.text:
                logger.warning("Reflector skips closing thread {}: no Where it stands", slug)
                continue
            self._threads.replace(slug, "closed", text)
            written.append(f"threads/closed/{slug}.md")
        return written

    def _applied(self, files: dict[str, str]) -> dict[str, str]:
        """Returns `files` with each block of edits applied to its file's current text.

        A file whose edits leave its text as it is drops out.
        """
        applied = {}
        for path, text in files.items():
            if not MemoryEdits.holds(text):
                applied[path] = text
                continue
            skill = SKILL.match(path)
            current = (
                self._folder.memory() if path == MEMORY else skill and self._folder.skill(skill[1])
            )
            if not current:
                logger.debug("Memory edits skipped: path={} reason='file absent'", path)
                continue
            if (edited := MemoryEdits.apply(current, text, path)) != current:
                applied[path] = edited
        return applied

    def _system_prompt(self) -> Path:
        path = self._prompts.file("reflector")
        skills = [
            f"# The skill {slug}\n\n{text}"
            for slug in SYSTEM_SKILLS
            if (text := _bundled(self._plugin, slug))
        ]
        composed = path.parents[1] / ROLE / "system_prompt.md"
        composed.parent.mkdir(parents=True, exist_ok=True)
        composed.write_text("\n\n".join([path.read_text().strip(), *skills]) + "\n")
        return composed

    async def _ask(self, message: str) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
        system_prompt = self._system_prompt()
        text, result = await self._gateway.ask_once(
            ROLE,
            message,
            system_prompt,
            system_prompt.parent,
            self._config.budget_usd,
            effort="medium",
            job_id=JOB,
        )
        if result.is_error:
            raise ValueError(f"Reflector reply is an error: {len(text)} characters")
        return reply_files(text)

    def _lines(self, turns: list[TurnRecord], exchanges: list[ExchangeSummary]) -> list[str]:
        """Returns each turn's line led by its time, each followed by the summaries before the next.

        The line of a turn carries the date when the day changes from the turn before it. A
        summary stamped before the first turn leads the lines, and one stamped after the last
        turn follows them.
        """
        pending = sorted(exchanges, key=lambda exchange: exchange.ts)
        lines = []
        day = None
        for turn in turns:
            while pending and pending[0].ts < turn.t_start:
                lines.append(self._tools_line(pending.pop(0)))
            moment = datetime.datetime.fromtimestamp(turn.t_start)
            stamp = moment.strftime("%H:%M" if moment.date() == day else "%Y-%m-%d %H:%M")
            day = moment.date()
            lines.append(f"[{stamp}] {turn_line(turn, self._owner, self._name)}")
        lines += [self._tools_line(exchange) for exchange in pending]
        return lines

    def _tools_line(self, exchange: ExchangeSummary) -> str:
        return f"({self._name}'s tools: {exchange.summary})"

    async def _message(self, turns: list[TurnRecord], exchanges: list[ExchangeSummary]) -> str:
        folder = self._folder
        defaults = self._defaults.read_text().strip() if self._defaults.is_file() else ""
        threads = self._threads.threads()
        logger.debug(
            "Reflector threads: count={} chars={}",
            len(threads),
            sum(len(thread.text) for thread in threads),
        )
        owned = [slug for slug in folder.owned() if folder.skill(slug)]
        said = " ".join(turn.text for turn in turns if turn.speaker == "user").lower()
        conversations = ", ".join(dict.fromkeys(turn.conversation_id for turn in turns))
        others = [
            slug for slug in folder.slugs() if slug not in owned and slug not in SYSTEM_SKILLS
        ]
        named = [slug for slug in others if _names(said, slug)]
        responder = self._prompts.text("responder").replace(f"{TOOL_SUMMARY}\n\n", "").strip()
        return "\n\n".join(
            [
                f"Today is {datetime.date.today().isoformat()}.",
                FIXED,
                "# The character\n" + self._character.text(),
                "# The responder brief\n" + responder,
                f"{DEFAULTS_HEADING}\n" + (defaults or "none"),
                "# The memory file\n" + (folder.memory() or "empty"),
                "# Your skills\n" + (_blocks(folder, owned) or "none"),
                "# The threads\n"
                + ("\n".join(_thread_block(thread) for thread in threads) or "none"),
                "# Review today\n"
                + (
                    "\n".join(_review_line(thread) for thread in threads if thread.folder == "open")
                    or "none"
                ),
                "# The owner's skills\n" + (", ".join(others) or "none"),
                "# The owner's skills named in the conversation\n"
                + (_blocks(folder, named) or "none"),
                f"# The conversation {conversations} since the last pass\n"
                + "\n".join(self._lines(turns, exchanges)),
            ]
        )


def turn_line(turn: TurnRecord, owner: OwnerName, name: str) -> str:
    """Returns the speaker line of `turn`, led by the owner's label or the assistant's name."""
    if turn.speaker == "user":
        return f"{owner.label}: {turn.text}"
    words = " ".join(part for part in (turn.bridge_text, turn.text) if part)
    return f"{name}: {words}"


def _bundled(plugin: Path, slug: str) -> str:
    file = plugin / "skills" / slug / "SKILL.md"
    return file.read_text().strip() if file.is_file() else ""


def _names(text: str, slug: str) -> bool:
    """Returns whether lower-case `text` names skill `slug`, with hyphens or spaces."""
    return slug in text or slug.replace("-", " ") in text


def _blocks(folder: MemoryFolder, slugs: list[str]) -> str:
    return "\n".join(f"=== skills/{slug}/SKILL.md\n{folder.skill(slug)}" for slug in slugs)


def _thread_block(thread: Thread) -> str:
    return f"=== threads/{thread.folder}/{thread.slug}.md\n{thread.text.strip()}"


def _review_line(thread: Thread) -> str:
    match = OPEN_QUESTIONS.search(thread.text)
    questions = " ".join(match[1].split()) if match else "none"
    return f"- {thread.slug} (last changed {thread.changed.isoformat()}): {questions}"


def reply_files(reply: str) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Returns the files of a pass reply by path, the instruction quoted and the summary of each.

    Raises:
        ValueError: The reply holds text outside its blocks or no block at all.
    """
    text = reply.strip()
    if text == NOTHING_NEW:
        return {}, {}, {}
    marks = list(FILE.finditer(text))
    if not marks or text[: marks[0].start()].strip():
        raise ValueError(f"Reflector reply is unusable: {len(text)} characters")
    ends = [mark.start() for mark in marks[1:]] + [len(text)]
    files = {
        (mark["close"] or "") + mark["path"]: text[mark.end() : end].strip() + "\n"
        for mark, end in zip(marks, ends, strict=True)
    }
    quotes = {
        mark["path"]: mark["instructed"].strip().strip('"') for mark in marks if mark["instructed"]
    }
    return (
        files,
        quotes,
        {mark["path"]: mark["summary"].strip() for mark in marks if mark["summary"]},
    )
