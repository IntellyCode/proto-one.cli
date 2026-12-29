import asyncio
import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Literal

from loguru import logger

from jarvis.config.usage_config import UsageConfig
from jarvis.memory.kv_store import KvStore
from jarvis.personality.owner_name import OwnerName
from jarvis.sdk.usage_pause import UsagePause

PAUSE_KEY = "usage.pause"
POLL_S = 60.0
GRACE_S = 60.0
"""How long after a known reset the probe runs, in seconds."""
RESET = re.compile(r"resets?\s+(.+)", re.IGNORECASE)


class UsageGate:
    """The one record of whether Claude usage is spent, and the schedule of the probe.

    The gate is `available` while the pause record is empty, `paused_until` while a known reset
    lies ahead, and `paused_unknown` when the reset time is known to have passed or is unknown.
    `observe_limit` starts a pause and `observe_success` ends it; each transition writes one
    `UsagePause` under `PAUSE_KEY`, and an empty value records availability. `seconds_until_probe`
    is None while available, the wait to a known reset plus `GRACE_S` when one lies ahead,
    and the wait after the last probe when the reset time is known to have passed or is unknown.
    `observe_failure` doubles the interval up to `probe_max_interval_s`. `run(probe)` asks
    `probe` when it is due and sleeps in steps of at most `POLL_S` between checks.
    """

    def __init__(
        self,
        config: UsageConfig,
        store: KvStore,
        owner: OwnerName,
        now: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]],
    ):
        self._config = config
        self._store = store
        self._owner = owner
        self._now = now
        self._sleep = sleep
        self._pause: UsagePause | None = None

    @property
    def available(self) -> bool:
        """Returns whether Claude usage is available."""
        return self._pause is None

    @property
    def state(self) -> Literal["available", "paused_until", "paused_unknown"]:
        """Returns the state named by the record and the current time."""
        if self._pause is None:
            return "available"
        if self._pause.resets_at is not None and self._pause.resets_at > self._now():
            return "paused_until"
        return "paused_unknown"

    def refusal(self) -> str:
        """Returns the configured refusal line, naming the reset when one is known."""
        when = _named_reset(self._pause)
        if when is None and self.state == "paused_until":
            when = datetime.fromtimestamp(self._pause.resets_at).strftime("%H:%M")
        if when is not None:
            return self._config.pause_line_until.format(owner=self._owner.label, when=when)
        return self._config.pause_line_unknown.format(owner=self._owner.label)

    async def load(self):
        """Reads the pause record from the store; an absent or unreadable record means available."""
        self._pause = _parsed(await self._store.get(PAUSE_KEY))

    async def observe_limit(self, detail: str | None, resets_at: float | None = None):
        """Records a limit that starts a new pause or advances the recorded one."""
        now = self._now()
        if self._pause is None:
            pause = UsagePause(
                paused_since=now,
                resets_at=resets_at,
                last_probe_ts=now,
                interval_s=self._config.probe_min_interval_s,
                attempts=0,
                detail=detail,
            )
            logger.warning("Claude usage is spent: {}", detail)
        else:
            pause = self._pause.model_copy(
                update={
                    "resets_at": resets_at if resets_at is not None else self._pause.resets_at,
                    "detail": detail if detail is not None else self._pause.detail,
                }
            )
            logger.debug("Claude usage limit observed again: {}", detail)
        await self._save(pause)

    async def observe_success(self):
        """Ends the pause; a gate that is already available writes nothing."""
        if self._pause is None:
            return
        logger.info("Claude usage is available again")
        await self._save(None)

    async def observe_failure(self):
        """Records a failed probe and doubles the wait to the next one."""
        if self._pause is None:
            return
        interval = min(self._pause.interval_s * 2, self._config.probe_max_interval_s)
        pause = self._pause.model_copy(
            update={
                "last_probe_ts": self._now(),
                "interval_s": interval,
                "attempts": self._pause.attempts + 1,
            }
        )
        logger.debug("Usage probe failed: attempts={} next_wait_s={}", pause.attempts, interval)
        await self._save(pause)

    def seconds_until_probe(self) -> float | None:
        """Returns the wait to the next probe, or None while usage is available."""
        pause = self._pause
        if pause is None:
            return None
        now = self._now()
        if pause.resets_at is not None and pause.resets_at > now:
            return max(0.0, pause.resets_at + GRACE_S - now)
        return max(0.0, (pause.last_probe_ts or 0.0) + pause.interval_s - now)

    async def run(self, probe: Callable[[], Awaitable[bool]]):
        """Probes at the scheduled times until cancelled.

        A probe that returns True ends the pause; one that returns False or raises doubles the
        wait. Between checks the loop sleeps at most `POLL_S`.
        """
        while True:
            delay = self.seconds_until_probe()
            if delay is None:
                await self._sleep(POLL_S)
                continue
            if delay > 0:
                await self._sleep(min(delay, POLL_S))
                continue
            try:
                recovered = await probe()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Usage probe failed")
                recovered = False
            logger.debug("Usage probe ran: recovered={}", recovered)
            if recovered:
                await self.observe_success()
            else:
                await self.observe_failure()

    async def _save(self, pause: UsagePause | None):
        before = self.state
        await self._store.set(PAUSE_KEY, "" if pause is None else pause.model_dump_json())
        self._pause = pause
        if self.state != before:
            logger.debug("Usage state changed: from={} to={}", before, self.state)


def _parsed(raw: str | None) -> UsagePause | None:
    if not raw:
        return None
    try:
        return UsagePause.model_validate_json(raw)
    except ValueError:
        logger.warning("Usage pause record is unreadable: {!r}", raw)
        return None


def _named_reset(pause: UsagePause | None) -> str | None:
    if pause is None or not pause.detail:
        return None
    match = RESET.search(pause.detail)
    return None if match is None else match.group(1).strip()
