import asyncio
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from loguru import logger

from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner

FRONT = (
    'function run(a){const p=Application("System Events").processes.whose('
    '{frontmost:true});if(!p.length)return "";'
    'return String(p[0].unixId())+"\\t"+String(p[0].bundleIdentifier())}'
)
RAISE = (
    'function run(a){Application("System Events").processes.whose('
    '{unixId:parseInt(a[0])})[0].frontmost=true;return "ok"}'
)


class FocusKeeper:
    """Reads which app is in front and gives the front back to it.

    `visit(app_bundle)` is the whole of a call that may bring an app forward: the app he works
    in is in front again after it, also with several apps visited at once. A front held by an
    app under visit counts as taken by us, so the app noted before stands; any other front is
    where he works now. The block runs beside other visits; a lock covers only each read of the
    front and each give-back.

    `front()` returns the frontmost process as `(pid, bundle_id)`, or None when no process is
    in front. `restore(before, app_bundle)` gives the front back to `before` when the process
    now in front is `app_bundle` and `before` was another process, and returns whether it did.
    Both calls answer with their result through every System Events error and a malformed reply,
    logged at warning. Both run fixed System Events scripts through `OsaRunner`.
    """

    def __init__(self, runner: OsaRunner):
        self._runner = runner
        self._lock = asyncio.Lock()
        self._visits: Counter[str] = Counter()
        self._his: tuple[int, str] | None = None

    @asynccontextmanager
    async def visit(self, app_bundle: str) -> AsyncIterator[None]:
        """Gives the front back from `app_bundle` after the block, however the block ends."""
        async with self._lock:
            front = await self.front()
            if front is not None and not self._visits[front[1]]:
                self._his = front
            self._visits[app_bundle] += 1
        try:
            yield
        finally:
            try:
                async with self._lock:
                    await self.restore(self._his, app_bundle)
            finally:
                self._visits[app_bundle] -= 1
                if not +self._visits:
                    self._his = None

    async def front(self) -> tuple[int, str] | None:
        """Returns the frontmost process as `(pid, bundle_id)`, or None when none is in front."""
        try:
            line = await self._runner.jxa(FRONT)
            if not line:
                return None
            pid, bundle_id = line.split("\t")
            return int(pid), bundle_id
        except (OsaError, TimeoutError, ValueError) as error:
            logger.warning("Front unread: {}", error)
            return None

    async def restore(self, before: tuple[int, str] | None, app_bundle: str) -> bool:
        """Gives the front back to `before` when `app_bundle` holds it, returning whether it did."""
        if before is None or before[1] == app_bundle:
            return False
        try:
            now = await self.front()
            if now is None or now[1] != app_bundle:
                return False
            await self._runner.jxa(RAISE, str(before[0]))
        except (OsaError, TimeoutError, ValueError) as error:
            logger.warning("Front kept by {}: {}", app_bundle, error)
            return False
        logger.debug("Front restored: to={} after={}", before[1], app_bundle)
        return True
