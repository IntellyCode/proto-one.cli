import asyncio
import datetime
from collections.abc import Callable
from pathlib import Path

from loguru import logger

from jarvis.config.memory_file_config import MemoryFileConfig
from jarvis.contracts import ExchangeSummary, TurnRecord
from jarvis.intentions import Intentions
from jarvis.memory.exchange_log import ExchangeLog
from jarvis.memory.kv_store import KvStore
from jarvis.memory.turn_log import TurnLog
from jarvis.notes import DUE_FORMAT, SYSTEM_SKILLS, Notes
from jarvis.personality.core_character import CoreCharacter
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.personality.standing_sections import DEFAULTS_HEADING
from jarvis.reflector.transcript_lines import TranscriptLines
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.usage_paused_error import UsagePausedError

ROLE = "memory"
JOB = "reflector"
LAST_TS = "memory_pass.last_ts"
EXCHANGE_CURSOR = "memory_pass.exchange_id"
TOOL_SUMMARY = "{tool_summary}"
FIXED = (
    "The character, the responder brief and the default preferences below are fixed: "
    "you only read them."
)


class Reflector:
    """Keeps the notes current from the turns since the last run.

    `start` runs the reflector in the background, at each handover and at a normal start; `close`
    waits for the running runs and runs a last one, within `shutdown_timeout_s` seconds, a
    guard against a hung connection. Runs take turns one at a time. A run reads the earliest
    `max_turns` kept turns after `memory_pass.last_ts`, asks one query and hands the reply to
    `Notes.apply`, holds its reminders through `Intentions.hold`, and moves the position to the
    last turn read. A failed or refused run leaves its turns for the next.

    The query runs in a fresh session with no tools, effort medium and a cap of `budget_usd`, in
    `<run_dir>/memory/`. Its system prompt holds `reflector.md` followed by the whole text of the
    bundled `SYSTEM_SKILLS`. Its message holds today's date, the fixed texts the reflector only
    reads (the character essay, the responder brief as System 1 reads it, without the
    `{tool_summary}` line, and the default preferences), the sections of `Notes.for_reflection`,
    and the turns, each of its rows led by its time, each turn followed by the exchange summaries
    stamped before the next one. The summaries are those stored after the row id
    `memory_pass.exchange_id`, so the message holds each once.

    Args:
        gateway: The Claude gateway.
        prompts: The prompt library.
        turns: The turn log.
        exchanges: The exchange log of the tool-call summaries.
        kv: The key-value store that holds the positions.
        notes: The files a reply changes.
        intentions: Holds the timed intentions of a reply.
        config: The `memory_file` section.
        owner: The owner's name, the label of user turns.
        name: The assistant's name, the label of assistant turns.
        character: The character of the preset, the essay the message holds.
        plugin: The bundled plugin root that holds the `SYSTEM_SKILLS`.
        defaults: The shipped default preferences file, read into each message.
        parse: Returns the epoch time of a local date-time in the configured zone.
    """

    def __init__(
        self,
        gateway: ClaudeGateway,
        prompts: PromptLibrary,
        turns: TurnLog,
        exchanges: ExchangeLog,
        kv: KvStore,
        notes: Notes,
        intentions: Intentions,
        config: MemoryFileConfig,
        owner: OwnerName,
        name: str,
        character: CoreCharacter,
        plugin: Path,
        defaults: Path,
        parse: Callable[[str], float],
    ):
        self._gateway = gateway
        self._prompts = prompts
        self._turns = turns
        self._exchanges = exchanges
        self._kv = kv
        self._notes = notes
        self._intentions = intentions
        self._config = config
        self._transcript = TranscriptLines(owner, name)
        self._character = character
        self._plugin = plugin
        self._defaults = defaults
        self._parse = parse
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
        """Folds the turns since the last run into the notes."""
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
        said = [turn.text for turn in turns if turn.speaker == "user"]
        reply = await self._ask(await self._message(turns, said, await self._kept_summaries(rows)))
        applied = self._notes.apply(reply, said)
        if applied is None:
            return
        for reminder in applied.reminders:
            await self._intentions.hold(reminder.text, self._parse(reminder.at), reminder.slug)
        await self._kv.set(LAST_TS, repr(turns[-1].t_start))
        if rows:
            await self._kv.set(EXCHANGE_CURSOR, str(rows[-1][0]))
        written = list(applied.written)
        logger.info(
            "Reflector read {} turns and wrote {}", len(turns), ", ".join(written) or "nothing"
        )
        logger.debug(
            "Reflector sections: turns={} sections={!r} chars={}",
            len(turns),
            written,
            sum(applied.written.values()),
        )
        logger.debug("Reflector overrides={}", applied.overrides)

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

    def _system_prompt(self) -> Path:
        path = self._prompts.file("reflector")
        skills = [
            f"# The skill {slug}\n\n{text}"
            for slug in SYSTEM_SKILLS
            if (text := _bundled(self._plugin, slug))
        ]
        composed = path.parents[1] / ROLE / "system_prompt.md"
        composed.parent.mkdir(parents=True, exist_ok=True)
        composed.write_text(
            "\n\n".join([path.read_text(encoding="utf-8").strip(), *skills]) + "\n",
            encoding="utf-8",
        )
        return composed

    async def _ask(self, message: str) -> str:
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
        return text

    async def _message(
        self, turns: list[TurnRecord], said: list[str], exchanges: list[ExchangeSummary]
    ) -> str:
        defaults = (
            self._defaults.read_text(encoding="utf-8").strip() if self._defaults.is_file() else ""
        )
        conversations = ", ".join(dict.fromkeys(turn.conversation_id for turn in turns))
        responder = self._prompts.text("responder").replace(f"{TOOL_SUMMARY}\n\n", "").strip()
        return "\n\n".join(
            [
                f"Today is {datetime.date.today().isoformat()}.",
                FIXED,
                "# The character\n" + self._character.text(),
                "# The responder brief\n" + responder,
                f"{DEFAULTS_HEADING}\n" + (defaults or "none"),
                self._notes.for_reflection(said, await self._intentions.held(DUE_FORMAT)),
                f"# The conversation {conversations} since the last pass\n"
                + "\n".join(self._transcript.lines(turns, exchanges)),
            ]
        )


def _bundled(plugin: Path, slug: str) -> str:
    file = plugin / "skills" / slug / "SKILL.md"
    return file.read_text(encoding="utf-8").strip() if file.is_file() else ""
