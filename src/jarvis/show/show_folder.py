import html
import shutil
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from jarvis.panel.panel_command import PanelKind

WEB = {".svg", ".html", ".htm", ".png", ".jpg", ".jpeg", ".gif", ".pdf"}
PICTURES = {".svg", ".png", ".jpg", ".jpeg", ".gif"}
MODELS = {".stl"}
CONTENT_NAMES = {"svg": "drawing.svg", "html": "page.html", "stl": "model.stl"}
VIEWER = (
    '<!doctype html><meta charset="utf-8"><meta name="color-scheme" content="light dark">'
    "<style>html,body{margin:0;height:100%;background:Canvas}"
    "body{display:flex;align-items:center;justify-content:center}"
    "img{max-width:100%;max-height:100%;object-fit:contain}</style>"
    '<img src="{name}">'
)


class ShowFolder:
    """The content folders of the panels, one per task under `root`.

    `write` and `copy` move the task's earlier files to the folder `<task_id>.previous` and put
    one content file in a fresh folder: a picture gets a viewer page `view.html` that fits it to
    the panel in the system's light or dark look and names it by its percent-encoded file name,
    shown as kind `picture`; a page or a PDF loads as it is; an STL loads as a model. Each returns
    the content file, the file the panel loads and the panel kind. `settle` removes the earlier
    files once the new content shows, and `restore` puts them back in place of the new content.
    A file above `max_bytes` raises `ValueError`, and so does a suffix outside the shown kinds.
    """

    def __init__(self, root: Path, max_bytes: int):
        self._root = root
        self._max_bytes = max_bytes

    def folder(self, task_id: str) -> Path:
        """Returns the content folder of `task_id`."""
        return self._root / task_id

    def write(
        self, task_id: str, kind: Literal["svg", "html", "stl"], content: str
    ) -> tuple[Path, Path, PanelKind]:
        """Writes `content` as the folder's one file of `kind`."""
        name = CONTENT_NAMES[kind]
        self._check_size(name, len(content.encode()))
        self._stage(task_id)
        source = self.folder(task_id) / name
        source.write_text(content, encoding="utf-8")
        return self._entry(source)

    def copy(self, task_id: str, path: Path) -> tuple[Path, Path, PanelKind]:
        """Copies `path` into the folder as its one file."""
        suffix = path.suffix.lower()
        if suffix not in WEB | MODELS:
            raise ValueError(
                "The panel shows .svg, .html, .htm, .png, .jpg, .jpeg, .gif, .pdf and .stl "
                f"files; {path.name} is a {suffix} file."
            )
        self._check_size(path.name, path.stat().st_size)
        self._stage(task_id)
        source = self.folder(task_id) / path.name
        shutil.copyfile(path, source)
        return self._entry(source)

    def clear(self, task_id: str):
        """Removes the content folder of `task_id` and its earlier files."""
        shutil.rmtree(self.folder(task_id), ignore_errors=True)
        shutil.rmtree(self._previous(task_id), ignore_errors=True)

    def settle(self, task_id: str):
        """Removes the files the task's folder held before its latest `write` or `copy`."""
        shutil.rmtree(self._previous(task_id), ignore_errors=True)

    def restore(self, task_id: str):
        """Puts back the files the task's folder held before its latest `write` or `copy`."""
        folder = self.folder(task_id)
        previous = self._previous(task_id)
        shutil.rmtree(folder, ignore_errors=True)
        if previous.exists():
            previous.rename(folder)

    def sweep(self, keep: set[str]):
        """Removes the content folder of every task outside `keep`."""
        for folder in self._root.glob("*"):
            if folder.is_dir() and folder.name not in keep:
                shutil.rmtree(folder, ignore_errors=True)

    def _entry(self, source: Path) -> tuple[Path, Path, PanelKind]:
        if source.suffix.lower() in PICTURES:
            view = source.with_name("view.html")
            reference = html.escape(quote(source.name), quote=True)
            view.write_text(VIEWER.replace("{name}", reference), encoding="utf-8")
            return source, view, "picture"
        if source.suffix.lower() in MODELS:
            return source, source, "model"
        return source, source, "web"

    def _stage(self, task_id: str):
        folder = self.folder(task_id)
        previous = self._previous(task_id)
        shutil.rmtree(previous, ignore_errors=True)
        if folder.exists():
            folder.rename(previous)
        folder.mkdir(mode=0o700, parents=True)

    def _previous(self, task_id: str) -> Path:
        return self._root / f"{task_id}.previous"

    def _check_size(self, name: str, size: int):
        if size <= self._max_bytes:
            return
        raise ValueError(
            f"{name} is {size / 1e6:.1f} MB; the panel takes up to "
            f"{self._max_bytes / 1e6:.0f} MB."
        )
