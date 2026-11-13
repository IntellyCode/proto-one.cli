from rich.text import Text
from textual.widgets import OptionList
from textual.widgets.option_list import Option

from jarvis.contracts import WorkerEvent
from jarvis.ui.palette import INK_DIM, WARM
from jarvis.ui.worker_digest import WorkerDigest


class WorkerPicker(OptionList):
    """The selectable worker rows of the work page: every worker task of the run.

    Each row holds its core, model, effort and status on one line and its `WorkerDigest`
    paragraph under it. The list scrolls when focused; arrow keys and the mouse select; Enter,
    a click or a double-click opens the worker view.
    """

    def show(self, workers: dict[str, WorkerEvent], digests: dict[str, WorkerDigest]) -> None:
        """Rebuilds the rows from `workers` and their `digests`.

        The task highlighted before the rebuild stays highlighted.
        """
        highlighted = self.highlighted_option
        keep = highlighted.id if highlighted is not None else None
        options = []
        for task_id, event in sorted(workers.items(), key=lambda item: item[1].ts):
            row = Text(f"{event.core or task_id} · {event.model or '—'} {event.effort} · "
                       f"{event.status}", style=f"bold {WARM}")
            digest = digests.get(task_id)
            row.append("\n" + ((digest.text() if digest else "") or event.summary),
                       style=INK_DIM)
            options.append(Option(row, id=task_id))
        self.clear_options()
        self.add_options(options)
        if keep is not None and keep in workers:
            self.highlighted = self.get_option_index(keep)
