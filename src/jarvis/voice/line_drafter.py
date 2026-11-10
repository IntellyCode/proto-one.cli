import asyncio
import re
from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.contracts import Heard, Reply
from jarvis.sdk.usage_paused_error import UsagePausedError
from jarvis.signals.reply_reader import ReplyReader
from jarvis.voice.prompt_rendering import opening_prompt
from jarvis.voice.voice_session import VoiceSession

WORD = re.compile(r"[\w']+")


class LineDrafter:
    """Drafts the turn's first line while the speaker pauses, on the live voice session.

    `draft()` cancels the running draft and starts a new one: the draft asks the voice session
    for the first line from the heard words, the lines the voice said in its latest turn and the
    current style. A draft that plays stays in the session's history as it is. A draft that
    completes and is discarded reaches the voice's next query as an `[Unspoken]` line.

    `take()` hands over the draft at commit when the words it was drafted from cover the
    committed words, waiting for a draft still being worded; a draft whose words fall short is
    discarded. A draft that meets a usage pause or a query failure is logged and yields no line.
    """

    def __init__(
        self,
        session: VoiceSession,
        style: Callable[[], Awaitable[str]],
        reader: ReplyReader,
    ):
        self._session = session
        self._style = style
        self._reader = reader
        self._draft: asyncio.Task[Reply | None] | None = None
        self._source = ""

    async def close(self):
        """Cancels the running draft and waits for it to end."""
        draft, self._draft = self._draft, None
        if draft is not None:
            draft.cancel()
            await asyncio.gather(draft, return_exceptions=True)

    def draft(self, heard: Heard, said: list[str]):
        """Starts drafting the first line from `heard`, discarding the earlier draft.

        Args:
            heard: The speakers' words at the pause, one run per speaker.
            said: The lines the voice spoke in its latest turn, in order.
        """
        self.discard()
        self._source = words(heard)
        self._draft = asyncio.create_task(self._drafted(heard, list(said)))

    def discard(self):
        """Cancels the running draft; a completed draft's line becomes an `[Unspoken]` line."""
        draft, self._draft = self._draft, None
        if draft is None:
            return
        if not draft.done():
            draft.cancel()
        elif not draft.cancelled() and (reply := draft.result()) is not None and reply.text:
            self._session.unspoken(reply.text)

    async def take(self, heard: Heard) -> Reply | None:
        """Returns the draft when its source words cover the words of `heard`, or None.

        A draft still being worded is awaited; a draft whose source words fall short of `heard`
        is discarded.
        """
        draft = self._draft
        if draft is None:
            return None
        committed = words(heard)
        if not covers(self._source, committed):
            logger.info("Line draft from {!r} falls short of {!r}", self._source, committed)
            self.discard()
            return None
        self._draft = None
        return await draft

    async def _drafted(self, heard: Heard, said: list[str]) -> Reply | None:
        if not self._session.available:
            return None
        try:
            prompt = opening_prompt(heard, said, await self._style())
            reply = self._reader.read(await self._session.word(prompt, draft=True))
        except UsagePausedError:
            logger.info("Line draft skipped: usage paused")
            return None
        except Exception as error:
            logger.opt(exception=error).warning("Line draft failed: {}", error)
            return None
        logger.info("Line draft from {!r}: {!r}", words(heard), reply.text)
        return reply


def words(heard: Heard) -> str:
    """Returns the words of every run of `heard`, in spoken order."""
    return " ".join(run.text for run in heard.runs)


def covers(source: str, heard: str) -> bool:
    """Returns whether the words of `source` begin with every word of `heard`, in order."""
    drafted = WORD.findall(source.lower())
    committed = WORD.findall(heard.lower())
    return drafted[: len(committed)] == committed
