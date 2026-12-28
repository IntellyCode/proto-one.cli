import asyncio
import datetime
import re
from collections.abc import Callable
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
from jarvis.reflector.reply_blocks import ReplyBlocks
from jarvis.reflector.transcript_lines import TranscriptLines
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.usage_paused_error import UsagePausedError

ROLE = "memory"
JOB = "reflector"
LAST_TS = "memory_pass.last_ts"
EXCHANGE_CURSOR = "memory_pass.exchange_id"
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
    `max_turns` kept turns after the stored `memory_pass.last_ts`, each of its rows led by its
    time (a turn with a reflex opener takes two rows), each turn followed by the exchange
    summaries stamped before the next turn. The exchange summaries are those stored after the row
    id `memory_pass.exchange_id`; the message holds each once, and a stored result moves that row
    id to the last summary it read.

    The message also holds a `# Review today` section: each open thread's slug, the date its
    file last changed and its Open questions, which every run reviews whatever its turns hold; and
    a `# Held for later` section: each open clock intention as `<local time> | <text>`, or `none`.

    The reply is `NOTHING NEW` or one `=== <path>` block per changed file. A block
    `=== close threads/open/<slug>.md` holds one sentence, the reason an open thread closes; code
    appends it, led by today's date, to the thread's Where it stands and moves the thread to
    `closed/`, leaving the rest of the thread as it is; a close whose closed thread is invalid is
    skipped with a warning. A block of `MemoryEdits` operations edits `MEMORY.md`, an existing
    skill or an existing thread, and a block of plain text is the whole file, as a new skill is. A
    thread path is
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
        parse: Callable[[str], float],
    ):
        self._gateway = gateway
        self._parse = parse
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
        self._transcript = TranscriptLines(owner, name)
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
            await self._message(turns, await self._kept_summaries(rows))
        )
        closes = {
            path.removeprefix(CLOSE): text for path, text in files.items() if path.startswith(CLOSE)
        }
        files = {path: text for path, text in files.items() if not path.startswith(CLOSE)}
        blocks = {path: text for path, text in files.items() if path.startswith(THREADS)}
        for path in blocks | closes:
            ThreadFolder.address(path)
        today = datetime.date.today()
        blocks = self._valid_threads(blocks)
        closes = self._valid_closes(closes, today)
        holds = {path: text for path, text in files.items() if path.startswith(INTENTIONS)}
        files = self._applied(
            {
                path: text
                for path, text in files.items()
                if not path.startswith(THREADS) and path not in holds
            }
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
        threads = [path for path, block in blocks.items() if self._threads.apply(path, block)]
        for path, reason in closes.items():
            slug = ThreadFolder.address(path)[1]
            if self._threads.close(slug, reason, today):
                threads.append(f"threads/closed/{slug}.md")
        threads += await self._hold(holds)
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

    async def _kept_summaries(
        self, rows: list[tuple[int, ExchangeSummary]]
    ) -> list[ExchangeSummary]:
        """Returns the summaries whose turn is not off the record, silent turns included."""
        summaries = []
        for _, summary in rows:
            turn = await self._turns.get(summary.ref)
            if turn is None or not turn.off_record:
                summaries.append(summary)
        return summaries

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
                    due_ts=self._parse(moment[1]),
                    cue=None,
                    status="open",
                    created_ts=datetime.datetime.now().timestamp(),
                )
            )
            written.append(path)
        return written

    def _valid_threads(self, blocks: dict[str, str]) -> dict[str, str]:
        """Returns the thread blocks whose resulting thread is valid, and logs each other block.

        A block of plain text is the thread it holds. A block of operations is checked on the text
        its edits leave on the thread of its slug. A block for an absent thread passes, and
        `ThreadFolder.apply` logs it.
        """
        valid = {}
        for path, block in blocks.items():
            text = block
            if MemoryEdits.holds(block):
                current = self._threads.thread(ThreadFolder.address(path)[1])
                if current is None:
                    valid[path] = block
                    continue
                text = MemoryEdits.apply(current.text, block, path)
            if (reason := ThreadFolder.check(text)) is None:
                valid[path] = block
            else:
                logger.warning("Reflector skips thread {}: {}", path, reason)
        return valid

    def _valid_closes(self, closes: dict[str, str], today: datetime.date) -> dict[str, str]:
        """Returns the close blocks whose closed thread is valid, and logs each other block.

        A block for a thread that cannot close passes, and `ThreadFolder.close` logs it.
        """
        valid = {}
        for path, reason in closes.items():
            text = self._threads.closing(ThreadFolder.address(path)[1], reason, today)
            if text is None or (why := ThreadFolder.check(text)) is None:
                valid[path] = reason
            else:
                logger.warning("Reflector skips closing thread {}: {}", path, why)
        return valid

    async def _held_lines(self) -> str:
        """Returns each open clock intention as `<local time> | <text>`, one per line."""
        rows = []
        for intention in await self._intentions.open():
            if intention.trigger == "clock" and intention.due_ts is not None:
                due = datetime.datetime.fromtimestamp(intention.due_ts).strftime("%Y-%m-%d %H:%M")
                rows.append(f"{due} | {intention.text}")
        return "\n".join(rows)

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
        return ReplyBlocks.parse(text)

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
                "# Review today\n" + ("\n".join(self._threads.review()) or "none"),
                "# Held for later\n" + (await self._held_lines() or "none"),
                "# The owner's skills\n" + (", ".join(others) or "none"),
                "# The owner's skills named in the conversation\n"
                + (_blocks(folder, named) or "none"),
                f"# The conversation {conversations} since the last pass\n"
                + "\n".join(self._transcript.lines(turns, exchanges)),
            ]
        )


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
