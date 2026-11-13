from textual.widgets import OptionList
from textual.widgets.option_list import Option

from jarvis.contracts import WorkerEvent


class WorkerPicker(OptionList):
    """The selectable worker rows of the work page.

    One option per worker task, with its core, status and latest step. Arrow keys and the mouse
    select; Enter or a click opens the worker.
    """

    def show(self, workers: dict[str, WorkerEvent], steps: dict[str, str]) -> None:
        """Rebuilds the rows from `workers` and their latest `steps`.

        The task highlighted before the rebuild stays highlighted.
        """
        highlighted = self.highlighted_option
        keep = highlighted.id if highlighted is not None else None
        options = []
        for task_id, event in sorted(workers.items(), key=lambda item: item[1].ts):
            line = f"{event.core} · {event.status} · {event.summary}"
            step = steps.get(task_id)
            if step:
                line = f"{line} · {step}"
            options.append(Option(line, id=task_id))
        self.clear_options()
        self.add_options(options)
        if keep is not None and keep in workers:
            self.highlighted = self.get_option_index(keep)
