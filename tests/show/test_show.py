import asyncio
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from loguru import logger

from jarvis.config.show_config import ShowConfig
from jarvis.panel.panel_event import PanelEvent
from jarvis.sdk.read_check import ReadCheck
from jarvis.show.show import Show
from jarvis.show.shown_panel import ShownPanel

FAKE = Path(__file__).parents[1] / "fakes" / "fake_panel_host.py"


def config() -> ShowConfig:
    """Returns the panel config the tests run with."""
    return ShowConfig(
        aspect="16:9",
        area=0.2,
        start_s=5.0,
        ack_s=0.3,
        max_bytes=1_000_000,
        artifact_chars=1_000,
        artifact_files=50,
        artifact_bytes=50_000_000,
    )


class Recorder:
    """Records the notes and touches a `Show` makes."""

    def __init__(self):
        self.notes: list[tuple[str, str]] = []
        self.noted = asyncio.Event()
        self.touched: list[str] = []

    async def notify(self, task_id: str, text: str):
        """Records the note and sets the event that reports it."""
        self.notes.append((task_id, text))
        self.noted.set()

    def touch(self, task_id: str):
        """Records the touch of `task_id`."""
        self.touched.append(task_id)


class StubClient:
    """Records the fields of every command a `Show` sends."""

    running = True

    def __init__(self):
        self.sent: list[tuple[str, dict[str, Any]]] = []

    async def send(self, op: str, **fields: Any) -> PanelEvent:
        """Records the command and answers it as shown."""
        self.sent.append((op, fields))
        return PanelEvent(event="shown", seq=1)

    async def close(self):
        """Takes the place of the helper's quit."""


class FrameClient(StubClient):
    """Answers `release` with the frame `[1.0, 2.0, 3.0, 4.0]`."""

    async def send(self, op: str, **fields: Any) -> PanelEvent:
        """Records the command; `release` answers `hidden` with a content frame."""
        self.sent.append((op, fields))
        if op == "release":
            return PanelEvent(event="hidden", seq=1, frame=[1.0, 2.0, 3.0, 4.0])
        return PanelEvent(event="shown", seq=1)


class FailingStore:
    """Raises `OSError` for every manifest write."""

    def write(self, panel: ShownPanel):
        """Raises `OSError` for the manifest of `panel`."""
        raise OSError("disk full")


async def asks(task_id: str, since: float) -> bool:
    """Answers every save check as the owner's word."""
    return True


def build(
    tmp_path: Path, mode: str = "normal", clock: Callable[[], float] = time.time
) -> tuple[Show, Recorder]:
    """Builds a `Show` over the fake host in `mode`."""
    recorder = Recorder()
    command = [sys.executable, str(FAKE)]
    if mode != "normal":
        command.append(f"--mode={mode}")
    show = Show(
        config(),
        tmp_path,
        SimpleNamespace(label="Ada"),
        recorder.notify,
        recorder.touch,
        lambda ts: datetime.fromtimestamp(ts, UTC),
        asks,
        clock=clock,
        command=command,
    )
    return show, recorder


async def test_show_content_puts_the_drawing_and_its_viewer_in_the_folder(tmp_path):
    show, _ = build(tmp_path)
    try:
        line = await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        assert line.startswith("Shown in the panel: «Joint».")
        folder = tmp_path / "show" / "K-1"
        assert sorted(path.name for path in folder.iterdir()) == [
            "drawing.svg",
            "panel.json",
            "view.html",
        ]
        assert show.panel("K-1").visible
    finally:
        await show.close()


async def test_a_second_show_replaces_the_files(tmp_path):
    show, _ = build(tmp_path)
    try:
        await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        await show.show_content("K-1", "core 1", "Page", "html", "<!doctype html>")
        folder = tmp_path / "show" / "K-1"
        assert sorted(path.name for path in folder.iterdir()) == ["page.html", "panel.json"]
        assert show.panel("K-1").title == "Page"
    finally:
        await show.close()


async def test_a_failed_redraw_keeps_the_previous_state(tmp_path):
    show, _ = build(tmp_path)
    try:
        await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        await show.show_content("K-1", "core 1", "load-error", "html", "<!doctype html>")
        stored = show.panel("K-1")
        assert stored.title == "Joint"
        assert stored.visible is True
        assert stored.closed_ts is None
        assert show.showing() == {"K-1"}
    finally:
        await show.close()


async def test_the_owners_close_hides_the_panel_and_tells_the_task(tmp_path):
    show, recorder = build(tmp_path)
    try:
        await show.show_content("K-1", "core 1", "owner-closes", "svg", "<svg/>")
        await asyncio.wait_for(recorder.noted.wait(), 2)
        assert recorder.notes[0][0] == "K-1"
        assert "Ada closed your panel showing «owner-closes»" in recorder.notes[0][1]
        panel = show.panel("K-1")
        assert not panel.visible
        assert panel.closed_ts is not None
    finally:
        await show.close()


async def test_reopen_shows_the_panel_again_and_an_unknown_task_lists_the_panels(tmp_path):
    show, _ = build(tmp_path)
    try:
        await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        await show.hide("K-1")
        assert await show.reopen("K-1") == "The panel shows «Joint» again."
        assert await show.reopen("K-9") == (
            "Task K-9 has an empty panel. Panels with content: K-1 «Joint»."
        )
    finally:
        await show.close()


async def test_a_crash_keeps_the_content_and_its_file(tmp_path):
    show, _ = build(tmp_path)
    try:
        await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        await show.show_content("K-2", "core 2", "crash", "svg", "<svg/>")
        assert (tmp_path / "show" / "K-2" / "drawing.svg").exists()
    finally:
        await show.close()


async def test_clear_removes_the_folder_and_the_panel(tmp_path):
    show, _ = build(tmp_path)
    try:
        await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        await show.clear("K-1")
        assert not (tmp_path / "show" / "K-1").exists()
        assert show.panel("K-1") is None
    finally:
        await show.close()


async def test_end_with_no_helper_starts_none(tmp_path):
    show, _ = build(tmp_path)
    await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
    await show.close()
    await show.end("K-1")
    assert show._client.running is False
    assert show.panel("K-1") is None
    assert (tmp_path / "show" / "K-1").exists() is False


async def test_sweep_removes_the_folder_of_a_task_outside_keep(tmp_path):
    show, _ = build(tmp_path)
    try:
        await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        await show.show_content("K-2", "core 2", "Bracket", "svg", "<svg/>")
        show.sweep({"K-2"})
        assert not (tmp_path / "show" / "K-1").exists()
        assert (tmp_path / "show" / "K-2").exists()
    finally:
        await show.close()


async def test_the_panel_manifest_holds_the_shown_panel(tmp_path):
    show, _ = build(tmp_path)
    try:
        await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        stored = ShownPanel.model_validate_json(
            (tmp_path / "show" / "K-1" / "panel.json").read_text()
        )
        assert (stored.title, stored.label, stored.kind) == ("Joint", "core 1", "picture")
    finally:
        await show.close()


async def test_a_sweep_restores_a_kept_panel_hidden(tmp_path):
    show, _ = build(tmp_path)
    try:
        await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        show.sweep({"K-1"})
        panel = show.panel("K-1")
        assert panel is not None
        assert not panel.visible
        await show.reopen("K-1")
    finally:
        await show.close()


async def test_no_display_keeps_the_content_hidden_and_writes_its_file(tmp_path):
    show, _ = build(tmp_path, mode="no-display")
    try:
        await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        assert (tmp_path / "show" / "K-1" / "drawing.svg").exists()
        assert not show.panel("K-1").visible
    finally:
        await show.close()


async def test_close_quits_the_fake_helper(tmp_path):
    show, _ = build(tmp_path)
    await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
    process = show._client._process
    await show.close()
    assert process.returncode == 0


async def test_showing_holds_the_tasks_whose_panels_are_visible(tmp_path):
    show, recorder = build(tmp_path)
    try:
        await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        assert show.showing() == {"K-1"}
        await show.hide("K-1")
        assert show.showing() == set()
        assert "K-1" in recorder.touched
        await show.show_content("K-1", "core 1", "owner-closes", "svg", "<svg/>")
        await asyncio.wait_for(recorder.noted.wait(), 2)
        assert show.showing() == set()
        assert "K-1" in recorder.touched
        await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        recorder.touched.clear()
        await show.show_content("K-2", "core 2", "crash", "svg", "<svg/>")
        assert show.showing() == set()
        assert "K-1" in recorder.touched
    finally:
        await show.close()


async def test_worker_tools_and_mind_tools_name_their_tools(tmp_path):
    show, _ = build(tmp_path)
    try:
        check = ReadCheck([tmp_path / "home"], [], tmp_path / "home")
        tools = show.worker_tools("K-1", "core 1", check)
        assert [tool.name for tool in tools] == [
            "show",
            "close_panel",
            "reopen_panel",
            "clear_panel",
            "save_artifact",
            "list_artifacts",
            "open_artifact",
            "export_artifact",
        ]
        again = show.worker_tools("K-1", "core 1", check)
        assert all(first is not second for first, second in zip(tools, again, strict=True))
        assert [tool.name for tool in show.mind_tools()] == ["reopen_panel", "close_panel"]
    finally:
        await show.close()


async def test_a_first_show_that_fails_to_load_leaves_no_panel(tmp_path):
    show, _ = build(tmp_path)
    try:
        await show.show_content("K-1", "core 1", "load-error", "html", "<!doctype html>")
        assert show.panel("K-1") is None
        assert not (tmp_path / "show" / "K-1").exists()
    finally:
        await show.close()


async def test_clear_sends_release_to_the_helper(tmp_path):
    show, _ = build(tmp_path)
    stub = StubClient()
    show._client = stub
    await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
    stub.sent.clear()
    await show.clear("K-1")
    assert [op for op, _ in stub.sent] == ["release"]
    assert stub.sent[0][1] == {"panel": "K-1"}


async def test_end_sends_release_to_the_helper(tmp_path):
    show, _ = build(tmp_path)
    stub = StubClient()
    show._client = stub
    await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
    stub.sent.clear()
    await show.end("K-1")
    assert [op for op, _ in stub.sent] == ["release"]


async def test_hide_then_reopen_draws_the_same_content(tmp_path):
    show, _ = build(tmp_path)
    stub = StubClient()
    show._client = stub
    await show.show_content("K-1", "core 1", "Joint", "svg", "<svg>1</svg>")
    await show.hide("K-1")
    stub.sent.clear()
    await show.reopen("K-1")
    assert [op for op, _ in stub.sent] == ["show"]
    panel = show.panel("K-1")
    assert stub.sent[0][1] == {
        "panel": "K-1",
        "title": "Joint · core 1",
        "kind": "picture",
        "file": panel.page,
        "root": str(Path(panel.page).parent),
        "frame": [],
    }
    assert (tmp_path / "show" / "K-1" / "drawing.svg").read_text() == "<svg>1</svg>"
    assert panel.visible is True


async def test_a_hide_stores_the_frame_the_helper_reports(tmp_path):
    show, _ = build(tmp_path)
    show._client = FrameClient()
    await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
    await show.hide("K-1")
    assert show.panel("K-1").frame == [1.0, 2.0, 3.0, 4.0]
    manifest = tmp_path / "show" / "K-1" / "panel.json"
    assert ShownPanel.model_validate_json(manifest.read_text()).frame == [1.0, 2.0, 3.0, 4.0]


async def test_a_reopen_sends_the_stored_frame(tmp_path):
    show, _ = build(tmp_path)
    client = FrameClient()
    show._client = client
    await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
    await show.hide("K-1")
    client.sent.clear()
    await show.reopen("K-1")
    assert [op for op, _ in client.sent] == ["show"]
    assert client.sent[0][1]["frame"] == [1.0, 2.0, 3.0, 4.0]


async def test_the_owners_close_stores_the_frame(tmp_path):
    show, _ = build(tmp_path)
    try:
        await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        show._owner_closed("K-1", [5.0, 6.0, 7.0, 8.0])
        await asyncio.gather(*show._notes)
        await asyncio.gather(*show._notes)
        assert show.panel("K-1").frame == [5.0, 6.0, 7.0, 8.0]
        manifest = tmp_path / "show" / "K-1" / "panel.json"
        assert ShownPanel.model_validate_json(manifest.read_text()).frame == [
            5.0,
            6.0,
            7.0,
            8.0,
        ]
    finally:
        await show.close()


async def test_a_disk_error_on_the_owners_close_is_logged(tmp_path):
    show, _ = build(tmp_path)
    try:
        await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
        show._store = FailingStore()
        failures: list[Any] = []
        sink = logger.add(failures.append, level="ERROR")
        try:
            show._owner_closed("K-1", [5.0, 6.0, 7.0, 8.0])
            await asyncio.gather(*show._notes, return_exceptions=True)
        finally:
            logger.remove(sink)
        assert [failure.record["level"].name for failure in failures] == ["ERROR"]
        assert isinstance(failures[0].record["exception"].value, OSError)
    finally:
        await show.close()


async def test_a_sweep_restores_the_frame(tmp_path):
    show, _ = build(tmp_path)
    show._client = FrameClient()
    await show.show_content("K-1", "core 1", "Joint", "svg", "<svg/>")
    await show.hide("K-1")
    show2, _ = build(tmp_path)
    try:
        show2.sweep({"K-1"})
        assert show2.panel("K-1").frame == [1.0, 2.0, 3.0, 4.0]
    finally:
        await show2.close()


async def test_a_close_after_a_hide_sends_no_notice(tmp_path):
    show, recorder = build(tmp_path)
    show._client = StubClient()
    await show.show_content("K-1", "core 1", "first", "svg", "<svg/>")
    await show.hide("K-1")
    show._owner_closed("K-1", [])
    await asyncio.gather(*show._notes)
    await asyncio.gather(*show._notes)
    assert recorder.notes == []
    assert recorder.touched == ["K-1"]
