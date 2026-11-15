from pathlib import Path

from jarvis.show.panel_store import PanelStore
from jarvis.show.shown_panel import ShownPanel


def stored(task_id: str, page: Path, frame: list[float] | None = None) -> ShownPanel:
    """Returns a panel of `task_id` whose page file is `page`."""
    return ShownPanel(
        task_id=task_id,
        title="Joint",
        label="core 1",
        kind="web",
        source=str(page),
        page=str(page),
        shown_ts=10.0,
        visible=False,
        closed_ts=None,
        frame=frame or [],
    )


def folder(tmp_path: Path, task_id: str) -> Path:
    """Makes the content folder of `task_id` with a page in it and returns the page path."""
    root = tmp_path / task_id
    root.mkdir(parents=True)
    page = root / "page.html"
    page.write_text("<svg/>")
    return page


def test_write_then_read_returns_the_panel(tmp_path):
    store = PanelStore(tmp_path)
    panel = stored("K-1", folder(tmp_path, "K-1"), [1.0, 2.0, 3.0, 4.0])
    store.write(panel)
    assert store.read("K-1") == panel


def test_read_of_a_panel_whose_page_left_is_none(tmp_path):
    store = PanelStore(tmp_path)
    page = folder(tmp_path, "K-1")
    store.write(stored("K-1", page))
    page.unlink()
    assert store.read("K-1") is None


def test_all_lists_the_readable_panels_only(tmp_path):
    store = PanelStore(tmp_path)
    store.write(stored("K-1", folder(tmp_path, "K-1")))
    folder(tmp_path, "K-2")
    gone = folder(tmp_path, "K-3")
    store.write(stored("K-3", gone))
    gone.unlink()
    assert [panel.task_id for panel in store.all()] == ["K-1"]


def test_write_leaves_no_temporary_file(tmp_path):
    store = PanelStore(tmp_path)
    store.write(stored("K-1", folder(tmp_path, "K-1")))
    assert sorted(path.name for path in (tmp_path / "K-1").iterdir()) == [
        "page.html",
        "panel.json",
    ]
