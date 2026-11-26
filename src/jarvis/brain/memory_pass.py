import asyncio
import datetime
import re

from loguru import logger

from jarvis.config.memory_file_config import MemoryFileConfig
from jarvis.contracts import TurnRecord
from jarvis.memory.kv_store import KvStore
from jarvis.memory.memory_folder import MEMORY, RECENT_LINES, SKILL, MemoryFolder
from jarvis.memory.turn_log import TurnLog
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.usage_paused_error import UsagePausedError

ROLE = "memory"
JOB = "memory-pass"
LAST_TS = "memory_pass.last_ts"
NOTHING_NEW = "NOTHING NEW"
SHORTEN_TRIES = 2
TEMPLATE = "skill-template"
FILE = re.compile(
    r"^=== (\S+)(?: summary: (.+?))?(?: instructed: (.+?))?[ \t]*$", re.MULTILINE
)


class MemoryPass:
    """Keeps the memory folder current from the turns since the pass last ran, one Sonnet query.

    `catch_up` runs the pass at start and waits for it up to `start_timeout_s` seconds; `start`
    runs it in the background at each handover; `close` waits for the running passes and runs a
    last one, within `shutdown_timeout_s` seconds. Runs take turns one
    at a time. Each run is one query in a fresh session on `memory_pass.md` with no
    tools, effort medium and a cap of `budget_usd`, in `<run_dir>/memory/`. Its message holds
    today's date, the memory file, the skill template, the skills the pass owns, the names of the
    owner's other skills with the whole text of each one a user turn names, and the latest
    `max_turns` kept turns after the stored `memory_pass.last_ts`, one speaker line each.

    The reply is `NOTHING NEW` or one `=== <path>` block per rewritten file; a skill's path line
    carries `summary: <one line>`, the message of the skill's git commit. An edit to a skill
    the pass does not own carries `instructed: <the owner's words>` on its path line, and counts
    as instructed when those words name the skill and stand in a user turn of the run, letter
    case aside. A memory file over
    `max_chars` goes back to be shortened, up to `SHORTEN_TRIES` times, each time the latest
    shortened file. `MemoryFolder.write` stores the reply, and a
    stored reply moves `memory_pass.last_ts` to the last turn it read; a failed run logs and
    leaves its turns for the next.

    Args:
        gateway: The Claude gateway.
        prompts: The prompt library.
        turns: The turn log.
        kv: The key-value store that holds `memory_pass.last_ts`.
        folder: The memory folder.
        config: The `memory_file` section.
        owner: The owner's name, the label of user turns.
        name: The assistant's name, the label of assistant turns.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        turns: TurnLog,
        kv: KvStore,
        folder: MemoryFolder,
        config: MemoryFileConfig,
        owner: OwnerName,
        name: str,
    ):
        self._gateway = gateway
        self._prompts = prompts
        self._turns = turns
        self._kv = kv
        self._folder = folder
        self._config = config
        self._owner = owner
        self._name = name
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()

    async def catch_up(self):
        """Starts a run and waits up to `start_timeout_s` for it; a longer run goes on behind."""
        task = self.start()
        if task is None:
            return
        done, _ = await asyncio.wait({task}, timeout=self._config.start_timeout_s)
        if not done:
            logger.warning(
                "Memory pass catch-up runs past {} s; it continues in the background",
                self._config.start_timeout_s,
            )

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
        turns = await self._turns.after(since, self._config.max_turns)
        if not turns:
            return
        self._folder.record_owner_edits()
        files, quotes, summaries = await self._ask(self._message(turns))
        for _ in range(SHORTEN_TRIES):
            memory = files.get(MEMORY, "")
            if (excess := self._folder.excess(memory)) is None:
                break
            files.update((await self._ask(shorten(memory, excess, self._folder.max_chars)))[0])
        said = [turn.text.lower() for turn in turns if turn.speaker == "user"]
        instructed = {
            slug
            for path, quote in quotes.items()
            if (skill := SKILL.match(path))
            and _names(quote.lower(), slug := skill[1])
            and any(quote.lower() in text for text in said)
        }
        refused = self._folder.write(files, instructed, summaries)
        await self._kv.set(LAST_TS, repr(turns[-1].t_start))
        written = [path for path in files if path not in refused]
        logger.info(
            "Memory pass read {} turns and wrote {}", len(turns), ", ".join(written) or "nothing"
        )

    async def _ask(self, message: str) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
        system_prompt = self._prompts.file("memory_pass")
        text, result = await self._gateway.ask_once(
            ROLE,
            message,
            system_prompt,
            system_prompt.parents[1] / ROLE,
            self._config.budget_usd,
            effort="medium",
            job_id=JOB,
        )
        if result.is_error:
            raise ValueError(f"Memory pass reply is an error: {text[:200]!r}")
        return reply_files(text)

    def _message(self, turns: list[TurnRecord]) -> str:
        folder = self._folder
        owned = [slug for slug in folder.owned() if folder.skill(slug)]
        said = " ".join(turn.text for turn in turns if turn.speaker == "user").lower()
        others = [slug for slug in folder.slugs() if slug not in owned and slug != TEMPLATE]
        named = [slug for slug in others if _names(said, slug)]
        return "\n\n".join(
            [
                f"Today is {datetime.date.today().isoformat()}.",
                f"# The memory file ({folder.max_chars} characters at most)\n"
                + (folder.memory() or "empty"),
                "# The skill template\n" + (folder.skill(TEMPLATE) or "absent"),
                "# Your skills\n" + (_blocks(folder, owned) or "none"),
                "# The owner's skills\n" + (", ".join(others) or "none"),
                "# The owner's skills named in the conversation\n"
                + (_blocks(folder, named) or "none"),
                "# The conversation since the last pass\n"
                + "\n".join(turn_line(turn, self._owner, self._name) for turn in turns),
            ]
        )


def shorten(memory: str, excess: str, max_chars: int) -> str:
    """Returns the message that sends `memory`, which `excess` describes, back to be shortened."""
    return (
        f"# Shorten\nThe memory file below {excess}. Rewrite it within {max_chars} characters, "
        f"aiming for {max_chars * 2 // 3}, and {RECENT_LINES} lines under Recent, and reply "
        f"with its `=== {MEMORY}` block alone.\n\n=== {MEMORY}\n{memory}"
    )


def turn_line(turn: TurnRecord, owner: OwnerName, name: str) -> str:
    """Returns the speaker line of `turn`, led by the owner's label or the assistant's name."""
    if turn.speaker == "user":
        return f"{owner.label}: {turn.text}"
    words = " ".join(part for part in (turn.bridge_text, turn.text) if part)
    return f"{name}: {words}"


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
        raise ValueError(f"Memory pass reply is unusable: {text[:200]!r}")
    ends = [mark.start() for mark in marks[1:]] + [len(text)]
    files = {
        mark[1]: text[mark.end() : end].strip() + "\n"
        for mark, end in zip(marks, ends, strict=True)
    }
    quotes = {mark[1]: mark[3].strip().strip('"') for mark in marks if mark[3]}
    return files, quotes, {mark[1]: mark[2].strip() for mark in marks if mark[2]}
