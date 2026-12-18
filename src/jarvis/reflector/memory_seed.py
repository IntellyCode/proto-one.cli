import datetime
import sqlite3
from pathlib import Path

from loguru import logger

from jarvis.config.memory_file_config import MemoryFileConfig
from jarvis.memory.kv_store import KvStore
from jarvis.memory.memory_folder import MEMORY, MemoryFolder
from jarvis.memory.turn_log import TurnLog
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.reflector.reflector import JOB, LAST_TS, ROLE
from jarvis.reflector.reply_blocks import ReplyBlocks
from jarvis.reflector.transcript_lines import TranscriptLines
from jarvis.sdk import ClaudeGateway

SEED_JOB = f"{JOB}-seed"
KINDS = ("fact", "preference", "lesson", "stance", "note")


class MemorySeed:
    """Writes the first `MEMORY.md` from Jarvis's old memories, in one Sonnet query.

    The query runs on `memory_seed.md` in a fresh session of the `memory` role with no tools,
    effort medium and a cap of `budget_usd`. Its message holds today's date, the persons, the
    active facts, preferences, lessons, stances and notes and the titles of the active gists of
    the old database `database`, opened read-only, and the latest `max_turns` kept turns, each as
    its labelled rows (a turn with a reflex opener takes two rows). The reply is the whole memory
    file, which `MemoryFolder.write` stores; the stored reply moves `memory_pass.last_ts` to the
    last turn it read.

    Args:
        gateway: The Claude gateway.
        prompts: The prompt library.
        turns: The turn log.
        kv: The key-value store that holds `memory_pass.last_ts`.
        folder: The memory folder.
        config: The `memory_file` section.
        owner: The owner's name, the label of user turns.
        name: The assistant's name, the label of assistant turns.
        database: The file of the old database.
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
        database: Path,
    ):
        self._gateway = gateway
        self._prompts = prompts
        self._turns = turns
        self._kv = kv
        self._folder = folder
        self._config = config
        self._owner = owner
        self._name = name
        self._transcript = TranscriptLines(owner, name)
        self._database = database

    async def run(self) -> bool:
        """Writes `MEMORY.md` when it is absent, and returns whether the file was written.

        A failed query logs and leaves the file absent for the next start.
        """
        if self._folder.memory():
            return False
        try:
            await self._write()
        except Exception:
            logger.exception("Memory seed failed; the next start tries again")
            return False
        return True

    async def _write(self):
        turns = await self._turns.after(0.0, self._config.max_turns)
        message = "\n\n".join(
            [
                f"Today is {datetime.date.today().isoformat()}.",
                *_old_memories(self._database),
                "# The latest turns\n" + "\n".join(self._transcript.line(turn) for turn in turns),
            ]
        )
        files = await self._ask(message)
        if (excess := self._folder.excess(files[MEMORY])) is not None:
            files = await self._ask(shorten(files[MEMORY], excess, self._folder.max_chars))
        self._folder.write(files, set())
        if turns:
            await self._kv.set(LAST_TS, repr(turns[-1].t_start))
        logger.debug("Memory seed wrote: chars={}", len(files[MEMORY]))

    async def _ask(self, message: str) -> dict[str, str]:
        system_prompt = self._prompts.file("memory_seed")
        text, result = await self._gateway.ask_once(
            ROLE,
            message,
            system_prompt,
            system_prompt.parents[1] / ROLE,
            self._config.budget_usd,
            effort="medium",
            job_id=SEED_JOB,
        )
        if result.is_error:
            raise ValueError(f"Memory seed reply is an error: {len(text)} characters")
        files, _, _ = ReplyBlocks.parse(text)
        if set(files) != {MEMORY}:
            raise ValueError(f"Memory seed reply holds {sorted(files)}, not {MEMORY}")
        return files


def shorten(memory: str, excess: str, max_chars: int) -> str:
    """Returns the message that sends `memory`, which `excess` describes, back to be shortened."""
    return (
        f"# Shorten\nThe memory file below {excess}. Rewrite it within {max_chars} characters "
        f"and reply with its `=== {MEMORY}` block alone.\n\n=== {MEMORY}\n{memory}"
    )


def _old_memories(database: Path) -> list[str]:
    """Returns the message sections of the old database's persons, memories and gist titles."""
    if not database.is_file():
        return []
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        persons = connection.execute(
            "SELECT group_concat(name, ', ') FROM person_names"
        ).fetchone()[0]
        sections = [f"# The persons\n{persons or 'none'}"]
        for kind in KINDS:
            rows = connection.execute(
                "SELECT text FROM memories WHERE kind = ? AND status = 'active' "
                "ORDER BY created_ts",
                (kind,),
            ).fetchall()
            sections.append(
                f"# The {kind}s\n" + ("\n".join(f"- {row[0]}" for row in rows) or "none")
            )
        titles = connection.execute(
            "SELECT json_extract(attrs, '$.title') FROM memories "
            "WHERE kind = 'gist' AND status = 'active' ORDER BY created_ts"
        ).fetchall()
    sections.append("# The gist titles\n" + ("\n".join(f"- {row[0]}" for row in titles) or "none"))
    return sections
