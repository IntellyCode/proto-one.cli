from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Static

from jarvis.contracts import WorkerEvent
from jarvis.ui.brain_state import BrainState
from jarvis.ui.palette import BG, INK_DIM, WARM
from jarvis.ui.pulse_panel import PulsePanel
from jarvis.ui.worker_digest import WorkerDigest
from jarvis.ui.worker_picker import WorkerPicker

LIVE = ("queued", "running", "waiting")
RECENT_HEAD = Text.assemble(("Recent", f"bold {WARM}"), ("   r resumes the selected task", INK_DIM))
WORK_MARGIN = 8
FOLD_HEIGHT = 26


class WorkView(Vertical):
    """The work page: the pulse panel of the system's own parts above the worker lists.

    The page keeps a margin of `WORK_MARGIN` columns on both sides. The `PulsePanel` shows what
    each part of the system is doing and when it last ran; under a heading that counts the
    open workers and the running ones, the `WorkerPicker` lists the tasks that are queued,
    running or waiting for the owner, each with a readable sentence. Under the heading Recent a
    second picker lists the tasks that ended, with their total time; the heading, which names the
    `r` key, and the picker show while such tasks exist. While the page is shorter than
    `FOLD_HEIGHT` rows the pulse panel folds to one line per card, which leaves the room to the
    worker lists. `show` redraws all three from the
    `BrainState`, the workers' digests and the recent events.
    """

    DEFAULT_CSS = f"""
    WorkView {{ height: 1fr; background: {BG}; padding: 1 {WORK_MARGIN} 0 {WORK_MARGIN}; }}
    WorkView #workers-head {{ height: 1; color: {WARM}; text-style: bold; }}
    WorkView #recent {{ height: auto; max-height: 10; }}
    WorkView #recent-head {{ height: 1; margin-top: 1; }}
    """

    def __init__(self, id: str | None = None) -> None:
        super().__init__(id=id)
        self.pulse = PulsePanel(id="pulse")
        self.picker = WorkerPicker(id="workers")
        self.recent = WorkerPicker(id="recent", resumable=True)

    def compose(self) -> ComposeResult:
        """Yields the pulse panel, the workers heading and the worker list."""
        yield self.pulse
        yield Static("Workers", id="workers-head")
        yield self.picker
        yield Static(RECENT_HEAD, id="recent-head")
        yield self.recent

    def on_resize(self) -> None:
        """Folds the pulse panel on a short page and unfolds it on a tall one."""
        self.pulse.fold(0 < self.size.height < FOLD_HEIGHT)

    def show(
        self,
        state: BrainState,
        digests: dict[str, WorkerDigest],
        recent: list[WorkerEvent],
    ) -> None:
        """Redraws the pulse panel, the live worker list and the recent list."""
        self.pulse.fold(0 < self.size.height < FOLD_HEIGHT)
        self.pulse.show(state)
        live = {
            task_id: event for task_id, event in state.workers.items() if event.status in LIVE
        }
        self.picker.show(live, digests)
        ended = {
            event.task_id: _of_last_run(event, state.workers.get(event.task_id))
            for event in recent
            if event.task_id not in live
        }
        self.recent.show(ended, {})
        self.recent.display = self.query_one("#recent-head").display = bool(ended)
        running = sum(event.status in ("queued", "running") for event in live.values())
        count = len(live)
        head = Text("Workers", style=f"bold {WARM}")
        if count:
            head.append(f"   {count} open · {running} at work", style=INK_DIM)
        self.query_one("#workers-head", Static).update(head)


def _of_last_run(event: WorkerEvent, seen: WorkerEvent | None) -> WorkerEvent:
    """Returns `event` with the start of the latest run this session saw, when it saw one."""
    if seen is None or seen.started_ts is None:
        return event
    return event.model_copy(update={"started_ts": seen.started_ts})
