import os
from pathlib import Path

from jarvis.show.shown_panel import ShownPanel


class PanelStore:
    """The panel metadata of the content folders under `root`, one `panel.json` per task.

    `write` replaces the task's manifest in one atomic replace; `read` returns the validated
    manifest when its page file exists and None when the page file is absent; `all` reads every
    manifest through `read`.
    """

    def __init__(self, root: Path):
        self._root = root

    def write(self, panel: ShownPanel):
        """Writes `panel` as the manifest of its task's content folder.

        The JSON goes into `panel.tmp` in the folder, which replaces `panel.json` in one rename.
        """
        path = self._root / panel.task_id / "panel.json"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(panel.model_dump_json())
        os.replace(temporary, path)

    def read(self, task_id: str) -> ShownPanel | None:
        """Returns the stored panel of `task_id` when its page file exists."""
        path = self._root / task_id / "panel.json"
        panel = ShownPanel.model_validate_json(path.read_text())
        if not Path(panel.page).is_file():
            return None
        return panel

    def all(self) -> list[ShownPanel]:
        """Returns every stored panel."""
        panels: list[ShownPanel] = []
        for path in self._root.glob("*/panel.json"):
            panel = self.read(path.parent.name)
            if panel is not None:
                panels.append(panel)
        return panels
