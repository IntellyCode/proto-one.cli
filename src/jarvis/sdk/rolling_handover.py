import asyncio
from collections.abc import Awaitable, Callable

from loguru import logger

from jarvis.sdk.sdk_session import connection_trouble

CHARS_PER_TOKEN = 4
RETRIES = 2
BACKOFF_S = 0.5


class RollingHandover[SESSION, EXTRA]:
    """The rolling context one conversation holds across its sessions.

    `lines` is the conversation's history, one speaker line per exchange, and `summary` is the
    summary of the lines before the most recent `carry_verbatim` tokens. `watch()` reads the
    context size of a finished reply: at `handover_at` it starts a background handover, and at
    `force_at` a forced one while no forced handover runs. A handover cuts `lines` at
    `carry_verbatim` tokens (4 characters per token), folds the earlier lines through `summarise`
    into the summary, opens a session through `open_session` with the summary and the carried
    lines, runs `prime` on it, and swaps it in under `lock`. A forced handover keeps the previous
    summary and leaves the earlier lines unsummarised.

    `open_session` returns the new session, its job id and an extra value the caller keeps, and
    `install` receives the session, that value and the lines exchanged while the handover ran.
    The swap reads the live job id again under `lock`: when it changed, the source session is
    gone and the session the handover opened closes. A failed attempt closes the session it
    opened, leaves the live session in place and runs again after `backoff_s`, doubling each
    time, for `retries` further attempts. A normal handover runs once per job id; a forced one
    runs again when a later reply reaches `force_at`.

    Args:
        handover_at: The context size that starts a handover, in tokens.
        force_at: The context size that starts a forced handover, in tokens.
        carry_verbatim: The most recent tokens the next session carries word for word.
        summarise: Folds the earlier lines into the summary.
        open_session: Opens the next session with the summary and the carried lines.
        close: Closes one session.
        prime: Primes a new session before the swap, when the caller has one.
        install: Keeps the caller's extra value and the lines exchanged during the handover.
        lock: The lock the live queries and the swap share.
        retries: The further attempts after a failed handover.
        backoff_s: The wait before the first further attempt; each later wait doubles.
        sleep: Waits between attempts.
        label: The name the log lines carry.
    """

    def __init__(
        self,
        *,
        handover_at: int,
        force_at: int,
        carry_verbatim: int,
        summarise: Callable[[str | None, list[str], str], Awaitable[str | None]],
        open_session: Callable[[str | None, list[str]], Awaitable[tuple[SESSION, str, EXTRA]]],
        close: Callable[[SESSION], Awaitable[None]],
        prime: Callable[[SESSION], Awaitable[None]] | None = None,
        install: Callable[[SESSION, EXTRA, list[str]], Awaitable[None]] | None = None,
        lock: asyncio.Lock | None = None,
        retries: int = RETRIES,
        backoff_s: float | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        label: str = "Handover",
    ):
        self._handover_at = handover_at
        self._force_at = force_at
        self._carry_verbatim = carry_verbatim
        self._summarise = summarise
        self._open_session = open_session
        self._close = close
        self._prime = prime
        self._install = install
        self._lock = lock or asyncio.Lock()
        self._retries = retries
        self._backoff_s = BACKOFF_S if backoff_s is None else backoff_s
        self._sleep = sleep
        self._label = label
        self._tried: str | None = None
        self._forcing: asyncio.Task[None] | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self.lines: list[str] = []
        self.summary: str | None = None
        self.session: SESSION | None = None
        self.job_id: str | None = None

    def attach(self, session: SESSION, job_id: str):
        """Makes `session` the live session under `job_id`."""
        self.session, self.job_id = session, job_id

    def detach(self):
        """Marks the live session closed; the lines and summary stay for the next connect."""
        self.session, self.job_id = None, None

    def clear(self):
        """Drops the conversation's lines, summary and live session."""
        self.session, self.job_id = None, None
        self.summary = None
        self._tried = None
        self.lines.clear()

    def restore(self, summary: str | None, lines: list[str]):
        """Sets the conversation's summary and lines."""
        self.summary = summary
        self.lines[:] = lines

    def carried(self) -> list[str]:
        """Returns the lines within the most recent `carry_verbatim` tokens."""
        return self.lines[_cut(self.lines, CHARS_PER_TOKEN * self._carry_verbatim) :]

    def watch(self, tokens: int | None):
        """Starts a handover when a finished reply reports `tokens` of context."""
        if tokens is None or self.job_id is None:
            return
        logger.debug(
            "Handover check: label={} job={} tokens={} handover_at={} force_at={}",
            self._label,
            self.job_id,
            tokens,
            self._handover_at,
            self._force_at,
        )
        if tokens >= self._force_at and (self._forcing is None or self._forcing.done()):
            logger.warning(
                "{} {} at {} tokens forces a handover", self._label, self.job_id, tokens
            )
            self._forcing = self._spawn(forced=True)
        elif tokens >= self._handover_at and self._tried != self.job_id:
            logger.debug(
                "Handover starts: label={} job={} tokens={}", self._label, self.job_id, tokens
            )
            self._tried = self.job_id
            self._spawn(forced=False)

    async def now(self) -> bool:
        """Runs a forced handover and returns whether the live session changed."""
        source = self.job_id
        task = self._forcing
        if task is not None and not task.done():
            await task
        else:
            await self._attempts(forced=True)
        return self.job_id != source

    async def close(self):
        """Cancels every running handover and closes the live session."""
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        session, self.session = self.session, None
        self.job_id = None
        if session is not None:
            await self._close(session)

    async def wait(self):
        """Waits for every handover that is running."""
        await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def _spawn(self, *, forced: bool) -> asyncio.Task[None]:
        task = asyncio.create_task(self._attempts(forced=forced))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _attempts(self, *, forced: bool):
        for attempt in range(self._retries + 1):
            logger.debug(
                "Handover attempt: label={} attempt={} of={}",
                self._label,
                attempt + 1,
                self._retries + 1,
            )
            if await self._attempt(forced=forced):
                return
            if attempt < self._retries:
                await self._sleep(self._backoff_s * 2**attempt)

    async def _attempt(self, *, forced: bool) -> bool:
        source, snapshot = self.job_id, len(self.lines)
        if source is None:
            return True
        cut = _cut(self.lines, CHARS_PER_TOKEN * self._carry_verbatim)
        aged, carried, summary = self.lines[:cut], self.lines[cut:], self.summary
        session: SESSION | None = None
        try:
            if aged and forced:
                logger.warning(
                    "{} forced from {} carries {} lines and leaves {} earlier lines "
                    "unsummarised",
                    self._label,
                    source,
                    len(carried),
                    len(aged),
                )
            elif aged:
                summary = await self._summarise(summary, aged, source)
            logger.debug(
                "Handover opening: label={} source={} aged={} carried={} forced={}",
                self._label,
                source,
                len(aged),
                len(carried),
                forced,
            )
            session, job_id, extra = await self._open_session(summary, carried)
            if self._prime is not None:
                await self._prime(session)
            async with self._lock:
                if self.job_id != source or self.session is None:
                    logger.debug(
                        "Handover discarded: label={} source={} live={}",
                        self._label,
                        source,
                        self.job_id,
                    )
                    await self._close(session)
                    return True
                caught_up = self.lines[snapshot:]
                old = self.session
                if self._install is not None:
                    await self._install(session, extra, caught_up)
                self.session, self.job_id = session, job_id
                self.summary = summary
                self.lines[:] = carried + caught_up
            try:
                await self._close(old)
            except Exception:
                logger.exception("{} could not close the session it replaced", self._label)
        except asyncio.CancelledError:
            if session is not None:
                await self._close(session)
            raise
        except Exception as error:
            if session is not None:
                await self._close(session)
            if connection_trouble(error):
                logger.warning(
                    "{} handover from {} failed on its connection: {}",
                    self._label,
                    source,
                    error,
                )
            else:
                logger.exception("{} handover from {} failed", self._label, source)
            return False
        logger.info(
            "{} handed over from {} to {}: {} lines summarised, {} carried, {} caught up",
            self._label,
            source,
            job_id,
            0 if forced else len(aged),
            len(carried),
            len(caught_up),
        )
        return True


def _cut(lines: list[str], chars: int) -> int:
    """Returns the index where the carried lines begin."""
    total = 0
    for index in range(len(lines) - 1, -1, -1):
        total += len(lines[index]) + 1
        if total > chars:
            return index + 1
    return 0
