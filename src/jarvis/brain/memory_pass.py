import asyncio
import datetime
import re
from pathlib import Path

from loguru import logger

from jarvis.config.memory_file_config import MemoryFileConfig
from jarvis.contracts import ExchangeSummary, TurnRecord
from jarvis.memory.exchange_log import ExchangeLog
from jarvis.memory.kv_store import KvStore
from jarvis.memory.memory_edits import MemoryEdits
from jarvis.memory.memory_folder import MEMORY, PROBLEMS, SKILL, MemoryFolder
from jarvis.memory.turn_log import TurnLog
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.standing_sections import DEFAULTS_HEADING
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.usage_paused_error import UsagePausedError

ROLE = "memory"
JOB = "memory-pass"
LAST_TS = "memory_pass.last_ts"
EXCHANGE_CURSOR = "memory_pass.exchange_id"
NOTHING_NEW = "NOTHING NEW"
TEMPLATE = "skill-template"
THINKING = "landau-thinking"
SYSTEM_SKILLS = (THINKING, TEMPLATE)
OVERRIDES = "[Overrides:"
TOOL_SUMMARY = "{tool_summary}"
FIXED = (
    "The character, the responder brief and the default preferences below are fixed: "
    "you only read them."
)
FILE = re.compile(r"^=== (\S+)(?: summary: (.+?))?(?: instructed: (.+?))?[ \t]*$", re.MULTILINE)


class MemoryPass:
    """Keeps the memory folder current from the turns since the pass last ran, one Sonnet query.

    `start` runs the pass in the background, at each handover and at a normal start; `close`
    waits for the running passes and runs a last one, within `shutdown_timeout_s` seconds, a
    guard against a hung connection. Runs take turns one at a time. Each run is one query in a
    fresh session with no tools, effort medium and a cap of `budget_usd`, in
    `<run_dir>/memory/`. Its system prompt holds `memory_pass.md` followed by the whole text of
    the bundled `landau-thinking` and `skill-template` skills. Its message holds today's date,
    the fixed texts the pass only reads (the character essay, the responder brief rendered as
    System 1 renders it, with the `{tool_summary}` line dropped, and the default preferences),
    the memory file, the skills the pass owns, the names of the owner's other skills with the
    whole text of each one a user turn names, and the earliest
    `max_turns` kept turns after the stored `memory_pass.last_ts`, one speaker line each led by
    its time, each followed by the exchange summaries stamped before the next turn. The exchange
    summaries are those stored after the row id `memory_pass.exchange_id`; the message holds each
    once, and a stored result moves that row id to the last summary it read.

    The reply is `NOTHING NEW` or one `=== <path>` block per changed file. A block of
    `MemoryEdits` operations edits `MEMORY.md` or an existing skill, and a block of plain text is
    the whole file, as a new skill is. A skill's path line carries `summary: <one line>`, the
    message of the skill's git commit. An edit to a skill the pass does not own carries
    `instructed: <the owner's words>` on its path line, and counts as instructed when those words
    name the skill and stand in a user turn of the run, letter case aside. A memory file over
    `max_chars` is refused with a warning and its turns wait for the next run.
    A `=== problems.md` block is appended to `problems.md` after the write. `MemoryFolder.write`
    stores the result, and a stored result moves `memory_pass.last_ts` to the last turn it read;
    a failed run logs and leaves its turns for the next.

    Args:
        gateway: The Claude gateway.
        prompts: The prompt library.
        turns: The turn log.
        exchanges: The exchange log of the tool-call summaries.
        kv: The key-value store that holds `memory_pass.last_ts`.
        folder: The memory folder.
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
                "Memory pass cut short after {} s; the next start catches up",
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
                logger.warning("Memory pass waits: usage paused")
            except Exception:
                logger.exception("Memory pass failed; its turns wait for the next run")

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
        problems = files.pop(PROBLEMS, "")
        files = self._applied(files)
        if (excess := self._folder.excess(files.get(MEMORY, ""))) is not None:
            logger.warning("Memory pass result refused: the memory file {}; its turns wait", excess)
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
        if problems:
            self._folder.append_problems(problems)
        await self._kv.set(LAST_TS, repr(turns[-1].t_start))
        if rows:
            await self._kv.set(EXCHANGE_CURSOR, str(rows[-1][0]))
        written = [path for path in files if path not in refused]
        logger.info(
            "Memory pass read {} turns and wrote {}", len(turns), ", ".join(written) or "nothing"
        )
        logger.debug(
            "Memory pass sections: turns={} sections={!r} chars={}",
            len(turns),
            written,
            sum(len(files[path]) for path in written),
        )
        logger.debug("Memory pass overrides={}", self._folder.memory().count(OVERRIDES))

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
        path = self._prompts.file("memory_pass")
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
            raise ValueError(f"Memory pass reply is an error: {len(text)} characters")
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
        raise ValueError(f"Memory pass reply is unusable: {len(text)} characters")
    ends = [mark.start() for mark in marks[1:]] + [len(text)]
    files = {
        mark[1]: text[mark.end() : end].strip() + "\n"
        for mark, end in zip(marks, ends, strict=True)
    }
    quotes = {mark[1]: mark[3].strip().strip('"') for mark in marks if mark[3]}
    return files, quotes, {mark[1]: mark[2].strip() for mark in marks if mark[2]}
