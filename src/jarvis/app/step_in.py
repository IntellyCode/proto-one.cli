import asyncio
import contextlib
import os
import time
from pathlib import Path

from loguru import logger

from jarvis.sdk.client_factory import DISALLOWED_TOOLS
from jarvis.ui import TerminalUI
from jarvis.workers.step_in import StepIn
from jarvis.workers.worker_pool import WorkerPool


class StepInRunner:
    """Opens a worker's Claude session in the terminal for the owner and gives it back.

    `start(task_id)` runs `open(task_id)` as a task and returns at once; while that task runs,
    `active` holds and a second `start` shows one line and returns. `open(task_id)` tells the
    screen when the worker is mid-step, releases its session, suspends the screen, runs
    `claude --resume` in the worker's folder with the worker's settings and tools, waits for
    the owner to exit, resumes the screen, reclaims the session and opens the work page.
    `close()` cancels a running step-in: the child is terminated and the session reclaimed.

    The child's tools, project settings and CLAUDE.md files follow `ClientFactory`'s rule for
    the worker: an auto worker that writes holds the four mutating built-ins, and an auto
    worker in a trusted folder loads its project settings.
    """

    def __init__(
        self,
        pool: WorkerPool,
        ui: TerminalUI,
        config_dir: Path | None,
        claude: str = "claude",
    ) -> None:
        self._pool = pool
        self._ui = ui
        self._config_dir = config_dir
        self._claude = claude
        self._task: asyncio.Task[None] | None = None
        self._opening: str | None = None

    @property
    def active(self) -> bool:
        """Returns whether a step-in runs, from the session's release to its reclaim."""
        return self._task is not None and not self._task.done()

    def start(self, task_id: str) -> None:
        """Starts the step-in of `task_id` as a task and returns."""
        if self.active:
            self._ui.show_system(
                f"One worker session opens at a time; {self._label(self._opening)} holds it"
            )
            return
        self._opening = task_id
        self._task = asyncio.create_task(self.open(task_id), name="step_in")
        self._task.add_done_callback(self._ended)

    async def close(self) -> None:
        """Cancels a running step-in and waits until its session is reclaimed."""
        if self._task is None:
            return
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)

    async def open(self, task_id: str) -> None:
        """Opens the task's session in the terminal until the owner leaves."""
        session = self._pool.session(task_id)
        if session is not None and session.busy:
            self._ui.show_system(f"{self._label(task_id)} opens when its current step ends")
        try:
            step = await self._pool.release_session(task_id)
        except KeyError:
            self._ui.show_system(f"{task_id} has no session to open")
            return
        started = time.time()
        try:
            async with self._ui.suspended() as terminal_fd:
                process = await asyncio.create_subprocess_exec(
                    *self._args(step),
                    cwd=step.cwd,
                    env=self._env(step),
                    stdin=0,
                    stdout=1,
                    stderr=terminal_fd,
                )
                try:
                    await process.wait()
                except asyncio.CancelledError:
                    process.terminate()
                    await process.wait()
                    raise
        finally:
            await self._pool.reclaim_session(task_id)
            logger.info("Owner left {} after {:.0f} s", task_id, time.time() - started)
            self._ui.show_work()

    def _label(self, task_id: str) -> str:
        record = next(
            (record for record in self._pool.all() if record.task_id == task_id), None
        )
        return record.core if record is not None and record.core else task_id

    def _ended(self, task: asyncio.Task[None]) -> None:
        with contextlib.suppress(asyncio.CancelledError):
            if task.exception() is not None:
                logger.opt(exception=task.exception()).error(
                    "Step-in of {} failed", self._opening
                )

    def _args(self, step: StepIn) -> list[str]:
        auto = step.mode == "auto"
        writes = auto and bool(step.add_dirs)
        tools = [*step.tools, *(DISALLOWED_TOOLS if writes else [])]
        args = [
            self._claude,
            f"--resume={step.session_id}",
            "--permission-mode",
            step.mode,
            "--settings",
            str(step.settings),
            "--tools",
            ",".join(tools),
            "--allowedTools",
            ",".join(step.allowed),
            "--strict-mcp-config",
        ]
        for folder in step.add_dirs:
            args.extend(("--add-dir", str(folder)))
        args.extend(("--setting-sources", "project" if auto and step.trusted else ""))
        return args

    def _env(self, step: StepIn) -> dict[str, str]:
        env = {**os.environ, "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}
        if self._config_dir is not None:
            env["CLAUDE_CONFIG_DIR"] = str(self._config_dir)
        if not (step.mode == "auto" and step.trusted):
            env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] = "1"
        return env
