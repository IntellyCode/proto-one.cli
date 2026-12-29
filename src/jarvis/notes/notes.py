import datetime
import re
from collections.abc import Callable
from pathlib import Path

from loguru import logger

from jarvis.notes.applied import Applied
from jarvis.notes.interpretations import Interpretations
from jarvis.notes.memory_edits import MemoryEdits
from jarvis.notes.memory_folder import MEMORY, SKILL, MemoryFolder
from jarvis.notes.reminder import Reminder
from jarvis.notes.reply_blocks import ReplyBlocks
from jarvis.notes.thread_folder import THREADS, Thread, ThreadFolder

SYSTEM_SKILLS = ("landau-thinking", "skill-template")
"""The bundled skills the reflector reads as its method, apart from the owner's skills."""
CLOSE = "close "
INTENTIONS = "intentions/"
DUE = re.compile(r"due: (\d{4}-\d{2}-\d{2} \d{2}:\d{2})")
DUE_FORMAT = "%Y-%m-%d %H:%M"
"""The local time of a reminder, as the reflector reads and writes it."""
OVERRIDES = "[Overrides:"


class Notes:
    """What Jarvis knows about the owner in files he can read.

    They are the memory file, the threads, the skills Jarvis keeps for him and their git
    history. Every write replaces its file atomically.

    A reflector reply is `NOTHING NEW` or one `=== <path>` block per changed file. A block of
    `MemoryEdits` operations edits `MEMORY.md`, an existing skill or an existing thread; a block
    of plain text is the whole file. A thread path is `threads/<folder>/<slug>.md`, and the block
    stores the thread in `<folder>`. `=== close threads/open/<slug>.md` holds one sentence, the
    reason, which closes the thread. A skill's path line carries `summary: <one line>`, its commit
    message, and, for a skill of the owner's, `instructed: <his words>`: the words name the skill
    and stand in what he said. `intentions/<slug>.md` holds `due: YYYY-MM-DD HH:MM` on its first
    line and then what Jarvis says at that time.

    Args:
        folder: The memory folder, `<data_dir>/memory`.
        skills_dir: The skills folder, shared with Claude Code.
        max_chars: The most characters `MEMORY.md` holds.
        now: The local time of an interpretation write, as `datetime.datetime.now`.
    """

    def __init__(
        self,
        folder: Path,
        skills_dir: Path,
        max_chars: int,
        now: Callable[[], datetime.datetime] = datetime.datetime.now,
    ):
        self._memory = MemoryFolder(folder, skills_dir, max_chars)
        self._threads = ThreadFolder(folder / "threads")
        self._interpretations = Interpretations(folder / "interpretations", now)

    @property
    def interpretations(self) -> Interpretations:
        """Returns the owner's `Interpretations` over `<data_dir>/memory/interpretations`."""
        return self._interpretations

    def create(self):
        """Writes `MEMORY.md` with its headings and no entries while the file is absent."""
        self._memory.create()

    def standing(self) -> str:
        """Returns `MEMORY.md` whole, empty while the file is absent."""
        return self._memory.memory()

    def index(self) -> str:
        """Returns the session index of the threads, as `ThreadFolder.index`."""
        return self._threads.index()

    def thread(self, slug: str) -> Thread | None:
        """Returns thread `slug`, open or closed, or None while there is none."""
        return self._threads.thread(slug)

    def thread_names(self) -> list[str]:
        """Returns the slug of every thread, open threads first."""
        return [thread.slug for thread in self._threads.threads()]

    def for_reflection(self, said: list[str], held: list[str]) -> str:
        """Returns the sections of the reflector's message about the notes.

        The owner's uncommitted skill edits are committed first. The sections are the memory
        file, the skills Jarvis owns, every thread whole, the open threads to review, the held
        reminders, the names of the owner's other skills and the whole text of each one he names.

        Args:
            said: The text of each of the owner's turns that the reflector reads.
            held: One `<time> | <text>` line per held reminder, its time as `DUE_FORMAT`.
        """
        folder = self._memory
        folder.record_owner_edits()
        threads = self._threads.threads()
        logger.debug(
            "Reflector threads: count={} chars={}",
            len(threads),
            sum(len(thread.text) for thread in threads),
        )
        owned = [slug for slug in folder.owned() if folder.skill(slug)]
        others = [
            slug for slug in folder.slugs() if slug not in owned and slug not in SYSTEM_SKILLS
        ]
        words = " ".join(said).lower()
        named = [slug for slug in others if _names(words, slug)]
        return "\n\n".join(
            [
                "# The memory file\n" + (folder.memory() or "empty"),
                "# Your skills\n" + (self._blocks(owned) or "none"),
                "# The threads\n"
                + ("\n".join(_thread_block(thread) for thread in threads) or "none"),
                "# Review today\n" + ("\n".join(self._threads.review()) or "none"),
                "# Held for later\n" + ("\n".join(held) or "none"),
                "# The owner's skills\n" + (", ".join(others) or "none"),
                "# The owner's skills named in the conversation\n"
                + (self._blocks(named) or "none"),
            ]
        )

    def apply(self, reply: str, said: list[str]) -> Applied | None:
        """Writes the files a reflector reply holds and returns what to report and hold.

        A thread that the reply leaves invalid, a close of a thread that cannot close, edits to
        an absent file, a reminder whose first line is no due time and a change to a skill of the
        owner's without his word are each skipped and logged.

        Args:
            reply: The reflector's reply.
            said: The text of each of the owner's turns that the reflector read.

        Returns:
            None, with nothing written, when the memory file would exceed its cap.

        Raises:
            ValueError: The reply, a path or a file breaks its format; nothing is written.
        """
        files, quotes, summaries = ReplyBlocks.parse(reply)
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
        files = self._edited(
            {
                path: text
                for path, text in files.items()
                if not path.startswith(THREADS) and path not in holds
            }
        )
        if (excess := self._memory.excess(files.get(MEMORY, ""))) is not None:
            logger.warning("Reflector result refused: the memory file {}; its turns wait", excess)
            return None
        heard = [text.lower() for text in said]
        instructed = {
            slug
            for path, quote in quotes.items()
            if (skill := SKILL.match(path))
            and _names(quote.lower(), slug := skill[1])
            and any(quote.lower() in text for text in heard)
        }
        refused = self._memory.write(files, instructed, summaries)
        written = {path: len(text) for path, text in files.items() if path not in refused}
        for path, block in blocks.items():
            if self._threads.apply(path, block):
                written[path] = len(block)
        for path, reason in closes.items():
            slug = ThreadFolder.address(path)[1]
            if self._threads.close(slug, reason, today):
                written[f"threads/closed/{slug}.md"] = len(reason)
        reminders = []
        for path, block in holds.items():
            due, _, text = block.partition("\n")
            if (moment := DUE.fullmatch(due.strip())) is None:
                logger.warning("Reflector skips intention {}: its due line is not a time", path)
                continue
            slug = path.removeprefix(INTENTIONS).removesuffix(".md")
            reminders.append(Reminder(slug=slug, at=moment[1], text=text.strip()))
            written[path] = len(block)
        return Applied(
            written=written,
            refused=refused,
            reminders=reminders,
            overrides=self._memory.memory().count(OVERRIDES),
        )

    def _blocks(self, slugs: list[str]) -> str:
        return "\n".join(
            f"=== skills/{slug}/SKILL.md\n{self._memory.skill(slug)}" for slug in slugs
        )

    def _edited(self, files: dict[str, str]) -> dict[str, str]:
        """Returns `files` with each block of edits applied to its file's current text.

        A file whose edits leave its text as it is drops out.
        """
        edited = {}
        for path, text in files.items():
            if not MemoryEdits.holds(text):
                edited[path] = text
                continue
            skill = SKILL.match(path)
            current = (
                self._memory.memory() if path == MEMORY else skill and self._memory.skill(skill[1])
            )
            if not current:
                logger.debug("Memory edits skipped: path={} reason='file absent'", path)
                continue
            if (result := MemoryEdits.apply(current, text, path)) != current:
                edited[path] = result
        return edited

    def _valid_threads(self, blocks: dict[str, str]) -> dict[str, str]:
        """Returns the thread blocks whose resulting thread is valid, and logs each other block.

        A block of operations is checked on the text its edits leave. A block for an absent
        thread passes, and `ThreadFolder.apply` logs it.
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


def _names(text: str, slug: str) -> bool:
    """Returns whether lower-case `text` names skill `slug`, with hyphens or spaces."""
    return slug in text or slug.replace("-", " ") in text


def _thread_block(thread: Thread) -> str:
    return f"=== threads/{thread.folder}/{thread.slug}.md\n{thread.text.strip()}"
