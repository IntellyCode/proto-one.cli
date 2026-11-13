from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Static

from jarvis.ui.brain_state import BrainState
from jarvis.ui.palette import BG, INK_DIM, WARM
from jarvis.ui.pulse_panel import PulsePanel
from jarvis.ui.worker_digest import WorkerDigest
from jarvis.ui.worker_picker import WorkerPicker

WORK_MARGIN = 8
FOLD_HEIGHT = 26


class WorkView(Vertical):
    """The work page: the pulse panel of the system's own parts above the worker list.

    The page keeps a margin of `WORK_MARGIN` columns on both sides. The `PulsePanel` shows what
    each part of the system is doing and when it last ran; under a heading that counts the
    workers and the running ones, the `WorkerPicker` lists every worker task with a readable
    sentence. While the page is shorter than `FOLD_HEIGHT` rows the pulse panel folds to one line
    per card, which leaves the room to the worker list. `show` redraws both from the
    `BrainState` and the workers' digests.
    """

    DEFAULT_CSS = f"""
    WorkView {{ height: 1fr; background: {BG}; padding: 1 {WORK_MARGIN} 0 {WORK_MARGIN}; }}
    WorkView #workers-head {{ height: 1; color: {WARM}; text-style: bold; }}
    """

    def __init__(self, id: str | None = None) -> None:
        super().__init__(id=id)
        self.pulse = PulsePanel(id="pulse")
        self.picker = WorkerPicker(id="workers")

    def compose(self) -> ComposeResult:
        """Yields the pulse panel, the workers heading and the worker list."""
        yield self.pulse
        yield Static("Workers", id="workers-head")
        yield self.picker

    def on_resize(self) -> None:
        """Folds the pulse panel on a short page and unfolds it on a tall one."""
        self.pulse.fold(0 < self.size.height < FOLD_HEIGHT)

    def show(self, state: BrainState, digests: dict[str, WorkerDigest]) -> None:
        """Redraws the pulse panel and the worker list."""
        self.pulse.fold(0 < self.size.height < FOLD_HEIGHT)
        self.pulse.show(state)
        self.picker.show(state.workers, digests)
        running = sum(event.status in ("queued", "running") for event in state.workers.values())
        count = len(state.workers)
        head = Text("Workers", style=f"bold {WARM}")
        if count:
            head.append(f"   {count} in all · {running} at work", style=INK_DIM)
        self.query_one("#workers-head", Static).update(head)
