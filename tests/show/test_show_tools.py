from pathlib import Path
from types import SimpleNamespace
from typing import Any

from jarvis.sdk.read_check import ReadCheck
from jarvis.show.show_tools import ShowTools
from jarvis.show.shown_panel import ShownPanel

OWNER = SimpleNamespace(label="Ada")


class FakeShow:
    """Records the panel calls and answers each with a fixed line."""

    def __init__(self, panels: dict[str, ShownPanel] | None = None):
        self.panels = panels or {}
        self.calls: list[tuple[Any, ...]] = []

    async def show_content(
        self, task_id: str, label: str, title: str, kind: str, content: str
    ) -> str:
        """Records the call and answers a fixed line."""
        self.calls.append(("show_content", task_id, label, title, kind, content))
        return "shown content"

    async def show_file(self, task_id: str, label: str, title: str, path: Path) -> str:
        """Records the call and answers a fixed line."""
        self.calls.append(("show_file", task_id, label, title, path))
        return "shown file"

    async def reopen(self, task_id: str) -> str:
        """Records the call and answers a fixed line."""
        self.calls.append(("reopen", task_id))
        return "reopened"

    async def hide(self, task_id: str) -> str:
        """Records the call and answers a fixed line."""
        self.calls.append(("hide", task_id))
        return "hidden"

    async def clear(self, task_id: str) -> str:
        """Records the call and answers a fixed line."""
        self.calls.append(("clear", task_id))
        return "cleared"

    def panel(self, task_id: str) -> ShownPanel | None:
        """Returns the stored panel of `task_id`."""
        return self.panels.get(task_id)


def check(tmp_path: Path) -> ReadCheck:
    home = tmp_path / "home"
    home.mkdir()
    return ReadCheck([home], [], home)


def worker(fake: FakeShow, checker: ReadCheck) -> list:
    return ShowTools(fake, OWNER).worker("K-1", "core 1", checker)


def handler(tools: list, name: str):
    return next(item.handler for item in tools if item.name == name)


def text(result: dict[str, Any]) -> str:
    return result["content"][0]["text"]


async def test_show_with_content_and_path_answers_one_of_them(tmp_path: Path):
    fake = FakeShow()
    result = await handler(worker(fake, check(tmp_path)), "show")(
        {"title": "Joint", "content": "<svg/>", "kind": "svg", "path": "/x.svg"}
    )
    assert text(result) == "Give `content` with `kind`, or `path`, one of them."
    assert fake.calls == []


async def test_show_content_without_kind_asks_for_it(tmp_path: Path):
    fake = FakeShow()
    result = await handler(worker(fake, check(tmp_path)), "show")(
        {"title": "Joint", "content": "<svg/>"}
    )
    assert text(result) == "Give `kind` with `content`: svg, html or stl."
    assert fake.calls == []


async def test_show_of_a_relative_path_asks_for_an_absolute_one(tmp_path: Path):
    fake = FakeShow()
    result = await handler(worker(fake, check(tmp_path)), "show")(
        {"title": "Joint", "path": "drawing.svg"}
    )
    assert text(result) == "Give the file's absolute path."
    assert fake.calls == []


async def test_show_of_a_path_outside_the_root_answers_the_policy_reason(tmp_path: Path):
    fake = FakeShow()
    checker = check(tmp_path)
    outside = tmp_path / "outside.svg"
    outside.write_text("<svg/>")
    reason = await checker.reason(str(outside))
    result = await handler(worker(fake, checker), "show")(
        {"title": "Joint", "path": str(outside)}
    )
    assert text(result) == f"{reason}; the panel shows files you can read."
    assert fake.calls == []


async def test_show_of_a_missing_file_asks_for_an_existing_path(tmp_path: Path):
    fake = FakeShow()
    missing = tmp_path / "home" / "missing.svg"
    result = await handler(worker(fake, check(tmp_path)), "show")(
        {"title": "Joint", "path": str(missing)}
    )
    assert text(result) == f"{missing} is missing; give the path of a file that exists."
    assert fake.calls == []


async def test_content_reaches_show_content_with_the_task_label(tmp_path: Path):
    fake = FakeShow()
    result = await handler(worker(fake, check(tmp_path)), "show")(
        {"title": "Joint", "kind": "svg", "content": "<svg/>"}
    )
    assert text(result) == "shown content"
    assert fake.calls == [("show_content", "K-1", "core 1", "Joint", "svg", "<svg/>")]


async def test_a_path_reaches_show_file(tmp_path: Path):
    fake = FakeShow()
    checker = check(tmp_path)
    drawing = tmp_path / "home" / "drawing.svg"
    drawing.write_text("<svg/>")
    result = await handler(worker(fake, checker), "show")(
        {"title": "Joint", "path": str(drawing)}
    )
    assert text(result) == "shown file"
    assert fake.calls == [("show_file", "K-1", "core 1", "Joint", drawing)]


async def test_the_worker_panel_tools_reach_their_own_panel(tmp_path: Path):
    fake = FakeShow()
    tools = worker(fake, check(tmp_path))
    assert text(await handler(tools, "reopen_panel")({})) == "reopened"
    assert text(await handler(tools, "close_panel")({})) == "hidden"
    assert text(await handler(tools, "clear_panel")({})) == "cleared"
    assert fake.calls == [("reopen", "K-1"), ("hide", "K-1"), ("clear", "K-1")]


async def test_the_mind_panel_tools_take_the_task_id(tmp_path: Path):
    fake = FakeShow()
    tools = ShowTools(fake, OWNER).mind()
    assert [item.name for item in tools] == ["reopen_panel", "close_panel"]
    assert text(await handler(tools, "reopen_panel")({"task_id": "K-2"})) == "reopened"
    assert text(await handler(tools, "close_panel")({"task_id": "K-2"})) == "hidden"
    assert fake.calls == [("reopen", "K-2"), ("hide", "K-2")]
