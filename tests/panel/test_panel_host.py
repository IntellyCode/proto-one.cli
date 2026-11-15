import io
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from Foundation import NSURL, NSDate, NSRunLoop
from WebKit import WKContentRuleListStore

from jarvis.panel.panel_command import PanelCommand
from jarvis.panel.panel_event import PanelEvent
from jarvis.panel.panel_geometry import MIN_HEIGHT, MIN_WIDTH, fit_frame, panel_frame, rect_tuple
from jarvis.panel.panel_host import BLOCK_RULES, PanelHost

WEBKIT_UNSUPPORTED = re.compile(r"[|{}]|\\[dDwWsSbB]|\(\?")
WIDE = 16 / 9
AREA = 0.2


def test_each_rule_blocks_one_network_scheme_in_webkits_grammar():
    rules = json.loads(BLOCK_RULES)
    patterns = [rule["trigger"]["url-filter"] for rule in rules]
    assert patterns == ["^https?://", "^wss?://", "^ftp://"]
    assert all(rule["action"]["type"] == "block" for rule in rules)
    assert all(WEBKIT_UNSUPPORTED.search(pattern) is None for pattern in patterns)
    for url in ("https://cdn.example/x.js", "http://x", "wss://x", "ws://x", "ftp://x"):
        assert any(re.match(pattern, url) for pattern in patterns)
    assert not any(re.match(pattern, "file:///tmp/x.html") for pattern in patterns)


def test_the_rule_list_compiles_in_webkit(tmp_path):
    store = WKContentRuleListStore.storeWithURL_(
        NSURL.fileURLWithPath_isDirectory_(str(tmp_path), True)
    )
    results = []
    store.compileContentRuleListForIdentifier_encodedContentRuleList_completionHandler_(
        "jarvis-test", BLOCK_RULES, lambda rules, error: results.append((rules, error))
    )
    deadline = time.monotonic() + 5
    while not results and time.monotonic() < deadline:
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.05))
    assert results
    rules, error = results[0]
    assert error is None
    assert rules is not None


def test_a_failed_rule_compile_refuses_every_web_show():
    out = io.StringIO()
    host = PanelHost(out, WIDE, AREA)
    host._compiled(None, "boom")
    command = PanelCommand(
        op="show", seq=1, panel="K-1", title="t", kind="web", file="/x/page.html", root="/x"
    )
    host.handle(command.model_dump_json() + "\n")
    events = [PanelEvent.model_validate_json(line) for line in out.getvalue().splitlines()]
    assert [event.event for event in events] == ["ready", "error"]
    assert events[1].seq == 1
    assert events[1].message == "load: the network block failed to compile (boom)"
    assert host._panels == {}


def test_the_end_of_the_input_stream_leaves():
    host = PanelHost(io.StringIO(), WIDE, AREA)
    left = threading.Event()
    host.leave = left.set
    host.read(io.StringIO(""))
    assert left.is_set()


def test_the_end_of_the_parent_leaves():
    host = PanelHost(io.StringIO(), WIDE, AREA)
    left = threading.Event()
    host.leave = left.set
    child = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE
    )
    threading.Thread(target=host.watch, args=(child.pid,), daemon=True).start()
    child.stdin.close()
    child.wait(5)
    assert left.wait(5)


def test_a_parent_already_gone_leaves_at_once():
    host = PanelHost(io.StringIO(), WIDE, AREA)
    left = threading.Event()
    host.leave = left.set
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait(5)
    threading.Thread(target=host.watch, args=(child.pid,), daemon=True).start()
    assert left.wait(5)


class FailingContent:
    """Raises the model's load failure on every build."""

    def web(self, file: str, root: str, frame: object) -> tuple[object, object]:
        """Raises the load failure."""
        raise ValueError("the model holds no geometry")

    def model(self, file: str, frame: object) -> object:
        """Raises the load failure."""
        raise ValueError("the model holds no geometry")


def stand_in_panel(seq: int = 0) -> SimpleNamespace:
    """Returns a stand-in for a `FloatingPanel` whose content view has a frame."""
    return SimpleNamespace(contentView=lambda: SimpleNamespace(frame=lambda: None), seq=seq)


def failing_host(monkeypatch: pytest.MonkeyPatch) -> tuple[PanelHost, io.StringIO]:
    """Returns a host on one stand-in screen whose views fail to build."""
    monkeypatch.setattr(
        "jarvis.panel.panel_host.NSScreen", SimpleNamespace(screens=lambda: [object()])
    )
    out = io.StringIO()
    host = PanelHost(out, WIDE, AREA)
    host._content = FailingContent()

    def new_panel(task: str, frame: list[float]) -> SimpleNamespace:
        panel = stand_in_panel()
        host._panels[task] = panel
        return panel

    host._new_panel = new_panel
    return host, out


class WorkingContent:
    """Builds a stand-in view for every show."""

    def web(self, file: str, root: str, frame: object) -> tuple[object, object]:
        """Returns a stand-in view and a guard that takes the fit callback."""
        return SimpleNamespace(), SimpleNamespace()

    def model(self, file: str, frame: object) -> object:
        """Returns a stand-in view."""
        return object()


def visible_panel(visible: bool, seq: int = 4) -> SimpleNamespace:
    """Returns a stand-in panel that records the redraw and reports `visible`."""
    panel = stand_in_panel(seq=seq)
    panel.isVisible = lambda: visible
    panel.setContentView_ = lambda view: None
    panel.setTitle_ = lambda title: None
    panel.orderFrontRegardless = lambda: None
    panel.stamp = None
    return panel


def shown_page(tmp_path: Path) -> str:
    """Writes a page in `tmp_path` and returns its path."""
    page = tmp_path / "page.html"
    page.write_text("<p>x</p>")
    return str(page)


def screen_host(monkeypatch: pytest.MonkeyPatch, panel: SimpleNamespace) -> PanelHost:
    """Returns a host on one stand-in screen that opens `panel` for every task."""
    monkeypatch.setattr(
        "jarvis.panel.panel_host.NSScreen", SimpleNamespace(screens=lambda: [object()])
    )
    host = PanelHost(io.StringIO(), WIDE, AREA)
    host._content = WorkingContent()
    host._new_panel = lambda task, frame: host._panels.setdefault(task, panel)
    return host


def rectangle(x: float, y: float, w: float, h: float) -> SimpleNamespace:
    """Returns a stand-in for an `NSRect`."""
    return SimpleNamespace(
        origin=SimpleNamespace(x=x, y=y), size=SimpleNamespace(width=w, height=h)
    )


def display_less_host(monkeypatch: pytest.MonkeyPatch) -> tuple[PanelHost, io.StringIO]:
    """Returns a host with no screen and content that builds."""
    monkeypatch.setattr("jarvis.panel.panel_host.NSScreen", SimpleNamespace(screens=lambda: []))
    out = io.StringIO()
    host = PanelHost(out, WIDE, AREA)
    host._content = WorkingContent()
    return host, out


def test_a_show_on_a_visible_panel_redraws_it_without_a_display(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    host, out = display_less_host(monkeypatch)
    panel = visible_panel(True)
    host._panels["K-1"] = panel
    command = PanelCommand(
        op="show", seq=5, panel="K-1", title="t", kind="web", file=shown_page(tmp_path),
        root=str(tmp_path),
    )
    host.handle(command.model_dump_json() + "\n")
    events = [PanelEvent.model_validate_json(line) for line in out.getvalue().splitlines()]
    assert [(event.event, event.seq) for event in events] == [("shown", 5)]
    assert panel.seq == 5


def test_a_show_on_a_hidden_panel_without_a_display_answers_no_display(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    host, out = display_less_host(monkeypatch)
    panel = visible_panel(False)
    host._panels["K-1"] = panel
    command = PanelCommand(
        op="show", seq=5, panel="K-1", title="t", kind="web", file=shown_page(tmp_path),
        root=str(tmp_path),
    )
    host.handle(command.model_dump_json() + "\n")
    events = [PanelEvent.model_validate_json(line) for line in out.getvalue().splitlines()]
    assert [(event.event, event.message) for event in events] == [("error", "no_display")]
    assert panel.seq == 4


def test_a_show_whose_panel_stays_hidden_answers_no_display(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setattr(
        "jarvis.panel.panel_host.NSScreen", SimpleNamespace(screens=lambda: [object()])
    )
    out = io.StringIO()
    host = PanelHost(out, WIDE, AREA)
    host._content = WorkingContent()
    panel = visible_panel(False)
    panel.orderOut_ = lambda sender: None
    panel.close = lambda: None
    panel.guard = None
    panel.frame = lambda: "FRAME"
    panel.contentRectForFrameRect_ = lambda frame: rectangle(10.0, 20.0, 300.0, 200.0)
    host._new_panel = lambda task, frame: host._panels.setdefault(task, panel)
    command = PanelCommand(
        op="show", seq=1, panel="K-1", title="t", kind="web", file=shown_page(tmp_path),
        root=str(tmp_path),
    )
    host.handle(command.model_dump_json() + "\n")
    events = [PanelEvent.model_validate_json(line) for line in out.getvalue().splitlines()]
    assert [(event.event, event.message) for event in events] == [("error", "no_display")]
    assert host._panels == {}


def test_a_show_whose_panel_is_visible_answers_shown(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setattr(
        "jarvis.panel.panel_host.NSScreen", SimpleNamespace(screens=lambda: [object()])
    )
    out = io.StringIO()
    host = PanelHost(out, WIDE, AREA)
    host._content = WorkingContent()
    panel = visible_panel(True)
    panel.orderOut_ = lambda sender: None
    panel.close = lambda: None
    panel.guard = None
    panel.frame = lambda: "FRAME"
    panel.contentRectForFrameRect_ = lambda frame: rectangle(10.0, 20.0, 300.0, 200.0)
    host._new_panel = lambda task, frame: host._panels.setdefault(task, panel)
    command = PanelCommand(
        op="show", seq=1, panel="K-1", title="t", kind="web", file=shown_page(tmp_path),
        root=str(tmp_path),
    )
    host.handle(command.model_dump_json() + "\n")
    events = [PanelEvent.model_validate_json(line) for line in out.getvalue().splitlines()]
    assert [(event.event, event.seq) for event in events] == [("shown", 1)]
    assert host._panels == {"K-1": panel}


def test_a_picture_show_takes_the_picture_ratio(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
):
    screen = SimpleNamespace(visibleFrame=lambda: rectangle(0.0, 0.0, 1440.0, 900.0))
    monkeypatch.setattr(
        "jarvis.panel.panel_host.NSScreen", SimpleNamespace(screens=lambda: [screen])
    )
    out = io.StringIO()
    host = PanelHost(out, WIDE, AREA)
    host._content = WorkingContent()
    applied: list[tuple[float, float, float, float]] = []
    panel = visible_panel(True)
    panel.orderOut_ = lambda sender: None
    panel.close = lambda: None
    panel.guard = None
    panel.frame = lambda: "FRAME"
    panel.contentRectForFrameRect_ = lambda frame: rectangle(100.0, 100.0, 400.0, 300.0)
    panel.frameRectForContentRect_ = lambda frame: frame
    panel.setFrame_display_ = lambda frame, display: applied.append(rect_tuple(frame))
    host._new_panel = lambda task, frame: host._panels.setdefault(task, panel)
    command = PanelCommand(
        op="show", seq=1, panel="K-1", title="t", kind="web", file=shown_page(tmp_path),
        root=str(tmp_path),
    )
    host.handle(command.model_dump_json() + "\n")
    panel.guard.on_size(2.0)
    expected = fit_frame((100.0, 100.0, 400.0, 300.0), 2.0, [(0.0, 0.0, 1440.0, 900.0)])
    assert applied == [expected]
    assert f"Panel K-1 fitted to {expected[2]:.0f} x {expected[3]:.0f}" in capsys.readouterr().err


def test_a_first_show_whose_view_fails_leaves_no_panel(monkeypatch: pytest.MonkeyPatch):
    host, out = failing_host(monkeypatch)
    command = PanelCommand(
        op="show", seq=1, panel="K-1", title="t", kind="model", file="/x/model.stl", root="/x"
    )
    host.handle(command.model_dump_json() + "\n")
    events = [PanelEvent.model_validate_json(line) for line in out.getvalue().splitlines()]
    assert [(event.event, event.message) for event in events] == [
        ("error", "load: the model holds no geometry")
    ]
    assert host._panels == {}


def test_a_redraw_whose_view_fails_keeps_the_panel(monkeypatch: pytest.MonkeyPatch):
    host, out = failing_host(monkeypatch)
    old = stand_in_panel(seq=4)
    host._panels["K-1"] = old
    command = PanelCommand(
        op="show", seq=5, panel="K-1", title="t", kind="web", file="/x/page.html", root="/x"
    )
    host.handle(command.model_dump_json() + "\n")
    assert host._panels == {"K-1": old}
    assert old.seq == 4


def test_a_release_closes_the_panel_and_drops_it():
    out = io.StringIO()
    host = PanelHost(out, WIDE, AREA)
    calls: list[str] = []
    panel = SimpleNamespace(
        orderOut_=lambda sender: calls.append("out"),
        close=lambda: calls.append("close"),
        guard=object(),
        frame=lambda: "FRAME",
        contentRectForFrameRect_=lambda frame: rectangle(10.0, 20.0, 300.0, 200.0),
    )
    host._panels["K-1"] = panel
    command = PanelCommand(op="release", seq=3, panel="K-1")
    host.handle(command.model_dump_json() + "\n")
    events = [PanelEvent.model_validate_json(line) for line in out.getvalue().splitlines()]
    assert [(event.event, event.seq, event.panel) for event in events] == [("hidden", 3, "K-1")]
    assert host._panels == {}
    assert calls == ["out", "close"]
    assert panel.guard is None


def test_the_owners_close_reports_and_releases_the_panel():
    out = io.StringIO()
    host = PanelHost(out, WIDE, AREA)
    calls: list[str] = []
    panel = SimpleNamespace(
        task="K-1", seq=7, slot=0, guard=object(),
        orderOut_=lambda sender: calls.append("out"),
        close=lambda: calls.append("close"),
        frame=lambda: "FRAME",
        contentRectForFrameRect_=lambda frame: rectangle(10.0, 20.0, 300.0, 200.0),
    )
    host._panels["K-1"] = panel
    host.owner_closed(panel)
    events = [PanelEvent.model_validate_json(line) for line in out.getvalue().splitlines()]
    assert [(event.event, event.seq, event.panel) for event in events] == [("closed", 7, "K-1")]
    assert host._panels == {}
    assert calls == ["out", "close"]
    assert panel.guard is None


def test_a_close_of_a_replaced_panel_leaves_the_new_one():
    out = io.StringIO()
    host = PanelHost(out, WIDE, AREA)
    calls: list[str] = []
    old = SimpleNamespace(
        task="K-1", seq=7, slot=0, guard=object(),
        orderOut_=lambda sender: calls.append("old out"),
        close=lambda: calls.append("old close"),
    )
    new = SimpleNamespace(
        task="K-1", seq=8, slot=0, guard=object(),
        orderOut_=lambda sender: calls.append("new out"),
        close=lambda: calls.append("new close"),
    )
    host._panels["K-1"] = new
    host.owner_closed(old)
    events = [PanelEvent.model_validate_json(line) for line in out.getvalue().splitlines()]
    assert [(event.event, event.seq, event.panel) for event in events] == [("closed", 7, "K-1")]
    assert host._panels == {"K-1": new}
    assert calls == []


def test_a_release_answers_with_the_panels_content_frame():
    out = io.StringIO()
    host = PanelHost(out, WIDE, AREA)
    panel = SimpleNamespace(
        orderOut_=lambda sender: None,
        close=lambda: None,
        guard=object(),
        frame=lambda: "FRAME",
        contentRectForFrameRect_=lambda frame: (
            rectangle(10.0, 20.0, 300.0, 200.0) if frame == "FRAME" else None
        ),
    )
    host._panels["K-1"] = panel
    host.handle(PanelCommand(op="release", seq=1, panel="K-1").model_dump_json() + "\n")
    event = PanelEvent.model_validate_json(out.getvalue().splitlines()[0])
    assert event.event == "hidden"
    assert event.frame == [10.0, 20.0, 300.0, 200.0]
    assert host._panels == {}


def test_a_release_of_an_unknown_panel_answers_with_an_empty_frame():
    out = io.StringIO()
    host = PanelHost(out, WIDE, AREA)
    host.handle(PanelCommand(op="release", seq=2, panel="K-9").model_dump_json() + "\n")
    event = PanelEvent.model_validate_json(out.getvalue().splitlines()[0])
    assert event.event == "hidden"
    assert event.frame == []


def test_the_owners_close_reports_the_frame_in_the_closed_event():
    out = io.StringIO()
    host = PanelHost(out, WIDE, AREA)
    panel = SimpleNamespace(
        task="K-1",
        seq=3,
        slot=0,
        guard=object(),
        orderOut_=lambda sender: None,
        close=lambda: None,
        frame=lambda: "FRAME",
        contentRectForFrameRect_=lambda frame: (
            rectangle(10.0, 20.0, 300.0, 200.0) if frame == "FRAME" else None
        ),
    )
    host._panels["K-1"] = panel
    host.owner_closed(panel)
    event = PanelEvent.model_validate_json(out.getvalue().splitlines()[0])
    assert event.event == "closed"
    assert event.seq == 3
    assert event.frame == [10.0, 20.0, 300.0, 200.0]
    assert host._panels == {}


def test_a_new_panel_takes_the_frame_of_its_command():
    host = PanelHost(io.StringIO(), WIDE, AREA)
    visible = (0.0, 0.0, 1000.0, 800.0)
    assert host._frame([1.0, 2.0, 400.0, 300.0], visible, 0, [visible]) == (
        1.0,
        2.0,
        400.0,
        300.0,
    )
    assert host._frame([], visible, 1, [visible]) == panel_frame(visible, WIDE, AREA, 1)


def test_a_stored_frame_off_every_screen_opens_on_the_nearest_screen():
    host = PanelHost(io.StringIO(), WIDE, AREA)
    visible = (0.0, 0.0, 1000.0, 800.0)
    assert host._frame([5000.0, 5000.0, 760.0, 560.0], visible, 0, [visible]) == (
        240.0,
        221.0,
        760.0,
        560.0,
    )


def test_a_new_panel_takes_the_lowest_free_slot():
    host = PanelHost(io.StringIO(), WIDE, AREA)
    host._panels = {"K-1": SimpleNamespace(slot=0), "K-3": SimpleNamespace(slot=2)}
    assert host._slot() == 1
    host._panels["K-2"] = SimpleNamespace(slot=1)
    assert host._slot() == 3


def test_a_release_frees_its_slot():
    host = PanelHost(io.StringIO(), WIDE, AREA)
    host._panels = {
        "K-1": SimpleNamespace(
            slot=0,
            orderOut_=lambda sender: None,
            close=lambda: None,
            frame=lambda: "FRAME",
            contentRectForFrameRect_=lambda frame: rectangle(10.0, 20.0, 300.0, 200.0),
        ),
        "K-2": SimpleNamespace(slot=1),
    }
    host.handle(PanelCommand(op="release", seq=1, panel="K-1").model_dump_json() + "\n")
    assert host._slot() == 0


def moving_panel() -> SimpleNamespace:
    """Returns a stand-in panel of task K-1 that reports a content rectangle."""
    return SimpleNamespace(
        task="K-1",
        seq=7,
        frame=lambda: "FRAME",
        contentRectForFrameRect_=lambda frame: rectangle(10.0, 20.0, 300.0, 200.0),
        orderOut_=lambda target: None,
    )


def test_a_quit_orders_every_panel_out_and_stops_the_loop(monkeypatch: pytest.MonkeyPatch):
    stopped: list[bool] = []
    monkeypatch.setattr(
        "jarvis.panel.panel_host.AppHelper",
        SimpleNamespace(
            callLater=lambda delay, func, *args: None, stopEventLoop=lambda: stopped.append(True)
        ),
    )
    out = io.StringIO()
    host = PanelHost(out, WIDE, AREA)
    ordered: list[str] = []
    panel = moving_panel()
    panel.orderOut_ = lambda target: ordered.append("K-1")
    host._panels["K-1"] = panel
    host.handle(PanelCommand(op="quit", seq=9).model_dump_json() + "\n")
    assert ordered == ["K-1"]
    assert stopped == [True]


def test_a_new_panel_takes_a_content_minimum_size():
    host = PanelHost(io.StringIO(), WIDE, AREA)
    panel = host._new_panel("K-1", [100.0, 100.0, 400.0, 300.0])
    try:
        size = panel.contentMinSize()
        assert (size.width, size.height) == (MIN_WIDTH, MIN_HEIGHT)
    finally:
        panel.close()


def test_a_show_of_the_same_file_keeps_the_panel_size(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    page = shown_page(tmp_path)
    panel = visible_panel(True)
    host = screen_host(monkeypatch, panel)
    command = PanelCommand(
        op="show", seq=1, panel="K-1", title="t", kind="web", file=page, root=str(tmp_path)
    )
    host.handle(command.model_dump_json() + "\n")
    assert panel.guard.on_size is not None
    host.handle(command.model_dump_json() + "\n")
    assert panel.guard.on_size is None


def test_a_show_of_a_changed_file_fits_the_panel(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    page = tmp_path / "page.html"
    page.write_text("<p>x</p>")
    panel = visible_panel(True)
    host = screen_host(monkeypatch, panel)
    command = PanelCommand(
        op="show", seq=1, panel="K-1", title="t", kind="web", file=str(page),
        root=str(tmp_path),
    )
    host.handle(command.model_dump_json() + "\n")
    page.write_text("<p>a wider page</p>")
    host.handle(command.model_dump_json() + "\n")
    assert panel.guard.on_size is not None
