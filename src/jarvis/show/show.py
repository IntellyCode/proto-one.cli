import asyncio
import sys
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from claude_agent_sdk import SdkMcpTool
from loguru import logger

from jarvis.config.show_config import ShowConfig
from jarvis.panel.panel_client import PanelClient
from jarvis.panel.panel_command import PanelKind
from jarvis.panel.panel_event import PanelEvent
from jarvis.people.owner_name import OwnerName
from jarvis.sdk.read_check import ReadCheck
from jarvis.show.artifact_store import ArtifactStore
from jarvis.show.artifact_tools import ArtifactTools
from jarvis.show.panel_store import PanelStore
from jarvis.show.show_folder import ShowFolder
from jarvis.show.show_tools import ShowTools
from jarvis.show.shown_panel import ShownPanel

PANEL_COMMAND = [sys.executable, "-m", "jarvis.panel.panel_host"]


class Show:
    """One floating panel per worker task, its content folder and the owner's saved artifacts.

    `show_content` and `show_file` replace a task's panel content and bring the panel front;
    `reopen` draws the stored content again, `hide` puts it away with its content kept, `clear`
    empties and closes it, and `end` does the same when the task's session closes. The calls on
    one task's panel run under that task's lock, one at a time in the order they arrive, and each
    task keeps one lock for the run. The owner closing a panel marks it closed and tells the task
    through `notify`, in a line naming the time. `showing` returns the tasks whose panels are on
    screen; the idle close keeps their sessions open. A panel leaving the screen calls `touch`,
    so its session's idle clock starts then. `sweep` removes the content folders of every task
    outside `keep`. `asks` tells whether the owner spoke since the later of the task's latest show
    and its latest saved artifact; `save_artifact` runs on it. `close` quits the helper and waits
    up to `ack_s` for the stores and notices in flight, including the notices they start. A
    reloaded run restores the panels of its resumed tasks from their content folders, hidden;
    `reopen` brings them back. Every method answers with the line a model reads. A show whose
    page fails to load keeps the earlier panel and its files, and a first show whose page fails
    to load leaves the task's panel list unchanged. A show that meets a timeout or a helper crash
    keeps the new content hidden for `reopen`, with the earlier panel's visibility. A show
    answered `no_display` keeps the new content hidden for `reopen`, marks the panel off screen
    and starts its session's idle clock. A show on a panel that is on screen redraws it and counts
    as shown. The frame the helper reports when the panel is released, hidden or closed by the
    owner is stored in `ShownPanel.frame` and `panel.json`, and every `show` sends it, so a
    reopen, a helper restart, a crash and a reload return the panel to the frame of its latest
    departure from the screen. Manifest writes run in a worker thread.
    """

    def __init__(
        self,
        config: ShowConfig,
        data_dir: Path,
        owner: OwnerName,
        notify: Callable[[str, str], Awaitable[Any]],
        touch: Callable[[str], Any],
        local: Callable[[float], datetime],
        asks: Callable[[str, float], Awaitable[bool]],
        clock: Callable[[], float] = time.time,
        command: list[str] = PANEL_COMMAND,
    ):
        self._config = config
        self._owner = owner
        self._notify = notify
        self._touch = touch
        self._local = local
        self._asks = asks
        self._clock = clock
        self.folder = ShowFolder(data_dir / "show", config.max_bytes)
        self._store = PanelStore(data_dir / "show")
        self.artifacts = ArtifactStore(data_dir / "artifacts")
        self._client = PanelClient(
            [
                *command,
                str(config.width),
                str(config.height),
                str(data_dir / "panel" / "rules"),
            ],
            config.start_s,
            config.ack_s,
            data_dir / "logs" / "panel.log",
            self._owner_closed,
            self._lost,
        )
        self._panels: dict[str, ShownPanel] = {}
        self._notes: set[asyncio.Task[Any]] = set()
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def show_content(
        self,
        task_id: str,
        label: str,
        title: str,
        kind: Literal["svg", "html", "stl"],
        content: str,
    ) -> str:
        """Puts `content` of `kind` in the task's panel and brings the panel front."""
        async with self._locks[task_id]:
            try:
                source, page, panel_kind = await asyncio.to_thread(
                    self.folder.write, task_id, kind, content
                )
            except ValueError as error:
                return str(error)
            return await self._present(task_id, label, title, source, page, panel_kind)

    async def show_file(self, task_id: str, label: str, title: str, path: Path) -> str:
        """Puts the file `path` in the task's panel and brings the panel front."""
        async with self._locks[task_id]:
            try:
                source, page, panel_kind = await asyncio.to_thread(
                    self.folder.copy, task_id, path
                )
            except ValueError as error:
                return str(error)
            return await self._present(task_id, label, title, source, page, panel_kind)

    async def reopen(self, task_id: str) -> str:
        """Brings the task's panel back where it was, its page started fresh."""
        async with self._locks[task_id]:
            panel = self._panels.get(task_id)
            if panel is None:
                return self._empty(task_id)
            full = await self._send(
                "show",
                panel=task_id,
                title=f"{panel.title} · {panel.label}",
                kind=panel.kind,
                file=panel.page,
                root=str(Path(panel.page).parent),
                frame=panel.frame,
            )
            if isinstance(full, Exception) or full.event != "shown":
                return self._problem(full, panel.title)
            panel.visible = True
            panel.closed_ts = None
            return f"The panel shows «{panel.title}» again."

    async def hide(self, task_id: str) -> str:
        """Puts the task's panel away and keeps its content."""
        async with self._locks[task_id]:
            return await self._hide(task_id)

    async def clear(self, task_id: str) -> str:
        """Empties and closes the task's panel."""
        async with self._locks[task_id]:
            if task_id in self._panels:
                await self._hide(task_id)
            await asyncio.to_thread(self.folder.clear, task_id)
            self._panels.pop(task_id, None)
        return "The panel is empty and closed."

    async def end(self, task_id: str):
        """Empties the task's panel when its session closes."""
        await self.clear(task_id)
        logger.info("Panel of {} cleared with its session", task_id)

    async def _hide(self, task_id: str) -> str:
        panel = self._panels.get(task_id)
        if panel is None:
            return self._empty(task_id)
        if self._client.running:
            outcome = await self._send("release", panel=task_id)
            if isinstance(outcome, PanelEvent):
                await self._remember(panel, outcome.frame)
        panel.visible = False
        self._touch(task_id)
        return f"The panel is put away; `reopen_panel` shows «{panel.title}» again."

    def sweep(self, keep: set[str]):
        """Removes the content folder of every task outside `keep` and restores the kept panels."""
        self.folder.sweep(keep)
        for panel in self._store.all():
            if panel.task_id in keep:
                panel.visible = False
                panel.closed_ts = None
                self._panels[panel.task_id] = panel

    async def close(self):
        """Quits the panel helper and waits up to `ack_s` for the stores and notices in flight."""
        await self._client.close()
        if self._notes:
            await asyncio.wait(set(self._notes), timeout=self._config.ack_s)

    def panel(self, task_id: str) -> ShownPanel | None:
        """Returns the stored panel of `task_id`, or None when it holds none."""
        return self._panels.get(task_id)

    def panels(self) -> list[ShownPanel]:
        """Returns every stored panel."""
        return list(self._panels.values())

    def showing(self) -> set[str]:
        """Returns the tasks whose panels are on the owner's screen."""
        return {task_id for task_id, panel in self._panels.items() if panel.visible}

    def worker_tools(
        self, task_id: str, label: str, check: ReadCheck
    ) -> list[SdkMcpTool[Any]]:
        """Returns the panel and artifact tools of the task `task_id`."""
        return [
            *ShowTools(self, self._owner).worker(task_id, label, check),
            *ArtifactTools(
                self,
                self.artifacts,
                self._owner,
                self._local,
                self._clock,
                self._asks,
                self._config,
            ).tools(task_id, label, check),
        ]

    def mind_tools(self) -> list[SdkMcpTool[Any]]:
        """Returns System 1's panel tools."""
        return ShowTools(self, self._owner).mind()

    async def _present(
        self,
        task_id: str,
        label: str,
        title: str,
        source: Path,
        page: Path,
        panel_kind: PanelKind,
    ) -> str:
        previous = self._panels.get(task_id)
        frame = [] if previous is None else previous.frame
        outcome = await self._send(
            "show",
            panel=task_id,
            title=f"{title} · {label}",
            kind=panel_kind,
            file=str(page),
            root=str(page.parent),
            frame=frame,
        )
        if isinstance(outcome, PanelEvent) and outcome.message.startswith("load:"):
            if previous is None:
                await asyncio.to_thread(self.folder.clear, task_id)
            else:
                await asyncio.to_thread(self.folder.restore, task_id)
            return self._problem(outcome, title)
        shown = isinstance(outcome, PanelEvent) and outcome.event == "shown"
        if shown:
            visible, closed_ts = True, None
        elif previous is not None:
            visible, closed_ts = previous.visible, previous.closed_ts
        else:
            visible, closed_ts = False, None
        if isinstance(outcome, PanelEvent) and outcome.message == "no_display" and visible:
            visible = False
            self._touch(task_id)
        self._panels[task_id] = ShownPanel(
            task_id=task_id,
            title=title,
            label=label,
            kind=panel_kind,
            source=str(source),
            page=str(page),
            shown_ts=self._clock(),
            visible=visible,
            closed_ts=closed_ts,
            frame=frame,
        )
        await self._write(self._panels[task_id])
        await asyncio.to_thread(self.folder.settle, task_id)
        if shown:
            return (
                f"Shown in the panel: «{title}». {self._owner.label} sees it over his work; "
                "a message tells you when he closes it."
            )
        return self._problem(outcome, title)

    async def _send(self, op: str, **fields: Any) -> PanelEvent | Exception:
        try:
            return await self._client.send(op, **fields)
        except (TimeoutError, ConnectionError) as error:
            return error

    def _owner_closed(self, panel: str, frame: list[float]):
        """Marks the panel `panel` closed and tells its task.

        `frame` is the content rectangle the helper reports. The close runs under the task's
        lock, so it meets the panel that a call in flight leaves.
        """
        task = asyncio.get_running_loop().create_task(self._closed(panel, frame))
        task.add_done_callback(self._settled)
        self._notes.add(task)

    async def _closed(self, panel: str, frame: list[float]):
        async with self._locks[panel]:
            stored = self._panels.get(panel)
            if stored is None:
                logger.debug("Closed event for {} finds no panel", panel)
                return
            await self._remember(stored, frame)
            if not stored.visible:
                logger.debug("Closed event for {} leaves the panel's state", panel)
                return
            ts = self._clock()
            stored.visible = False
            stored.closed_ts = ts
            self._touch(panel)
            logger.info("Owner closed the panel of {}", panel)
            line = (
                f"{self._owner.label} closed your panel showing «{stored.title}» at "
                f"{self._local(ts):%H:%M}. It stays closed until he or I ask to see it again; "
                "then `reopen_panel` shows it again where it was, its page started fresh."
            )
            task = asyncio.get_running_loop().create_task(self._notify(panel, line))
            task.add_done_callback(self._settled)
            self._notes.add(task)

    def _settled(self, task: asyncio.Task[Any]):
        """Discards `task` from `_notes` and logs the exception it ended with at ERROR."""
        self._notes.discard(task)
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            logger.opt(exception=error).error("A panel note failed")

    async def _remember(self, panel: ShownPanel, frame: list[float]):
        if frame:
            panel.frame = frame
            await self._write(panel)

    async def _write(self, panel: ShownPanel):
        await asyncio.to_thread(self._store.write, panel)

    def _lost(self):
        for task_id, panel in self._panels.items():
            if panel.visible:
                panel.visible = False
                self._touch(task_id)

    def _empty(self, task_id: str) -> str:
        contents = ", ".join(f"{panel.task_id} «{panel.title}»" for panel in self.panels())
        if not contents:
            return f"Task {task_id} has an empty panel. Every panel is empty."
        return f"Task {task_id} has an empty panel. Panels with content: {contents}."

    def _problem(self, outcome: PanelEvent | Exception, title: str) -> str:
        if isinstance(outcome, TimeoutError):
            return (
                f"The panel stopped answering and restarts with the next call; «{title}» stays "
                "ready for `reopen_panel`."
            )
        if isinstance(outcome, ConnectionError):
            return (
                f"The panel helper ended and starts again with the next call; «{title}» stays "
                "ready for `reopen_panel`."
            )
        if outcome.message == "no_display":
            return (
                f"The panel waits for a display: `reopen_panel` shows «{title}» once a display "
                "is attached."
            )
        return f"The panel failed to load «{title}»: {outcome.message.removeprefix('load: ')}"
