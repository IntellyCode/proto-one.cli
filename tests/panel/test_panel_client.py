import asyncio
import sys
from pathlib import Path

import pytest

from jarvis.panel.panel_client import PanelClient

FAKE = Path(__file__).parents[1] / "fakes" / "fake_panel_host.py"


def build(
    tmp_path: Path,
    mode: str = "normal",
    start_s: float = 5.0,
    on_closed=None,
    on_lost=None,
) -> PanelClient:
    """Builds a client over the fake host in `mode`."""
    return PanelClient(
        [sys.executable, str(FAKE), f"--mode={mode}", "760", "560"],
        start_s=start_s,
        ack_s=0.3,
        log_path=tmp_path / "panel.log",
        on_closed=on_closed or (lambda panel, frame: None),
        on_lost=on_lost or (lambda: None),
    )


async def test_a_show_answers_shown_with_its_seq(tmp_path):
    client = build(tmp_path)
    try:
        event = await client.send("show", panel="K-1", title="t", file="/x", root="/")
        assert event.event == "shown"
        assert event.seq == 1
        assert client.displays == 1
    finally:
        await client.close()


async def test_two_sends_number_their_commands_apart(tmp_path):
    client = build(tmp_path)
    try:
        first = await client.send("show", panel="K-1", title="t", file="/x", root="/")
        second = await client.send("show", panel="K-1", title="t", file="/x", root="/")
        assert (first.seq, second.seq) == (1, 2)
    finally:
        await client.close()


async def test_the_owners_close_reaches_on_closed(tmp_path):
    closed = asyncio.Event()
    calls: list[str] = []

    def on_closed(panel: str, frame: list[float]):
        calls.append(panel)
        closed.set()

    client = build(tmp_path, on_closed=on_closed)
    try:
        await client.send(
            "show", panel="K-1", title="owner-closes", file="/x", root="/"
        )
        await asyncio.wait_for(closed.wait(), 2)
        assert calls == ["K-1"]
    finally:
        await client.close()


async def test_a_closed_event_passes_its_frame(tmp_path):
    closed = asyncio.Event()
    frames: list[list[float]] = []

    def on_closed(panel: str, frame: list[float]):
        frames.append(frame)
        closed.set()

    client = build(tmp_path, on_closed=on_closed)
    try:
        await client.send(
            "show", panel="K-1", title="owner-closes", file="/x", root="/"
        )
        await asyncio.wait_for(closed.wait(), 2)
        assert frames == [[]]
    finally:
        await client.close()


async def test_a_hang_times_out_and_the_next_send_starts_a_fresh_helper(tmp_path):
    lost = asyncio.Event()
    client = build(tmp_path, on_lost=lost.set)
    try:
        with pytest.raises(TimeoutError):
            await client.send("show", panel="K-1", title="hang", file="/x", root="/")
        await asyncio.wait_for(lost.wait(), 2)
        event = await client.send("show", panel="K-1", title="t", file="/x", root="/")
        assert event.event == "shown"
    finally:
        await client.close()


async def test_a_crash_raises_connection_error_and_the_next_send_works(tmp_path):
    lost = asyncio.Event()
    client = build(tmp_path, on_lost=lost.set)
    try:
        with pytest.raises(ConnectionError):
            await client.send("show", panel="K-1", title="crash", file="/x", root="/")
        await asyncio.wait_for(lost.wait(), 2)
        event = await client.send("show", panel="K-1", title="t", file="/x", root="/")
        assert event.event == "shown"
    finally:
        await client.close()


async def test_a_silent_helper_times_out_at_start(tmp_path):
    client = build(tmp_path, mode="silent", start_s=0.3)
    try:
        with pytest.raises(TimeoutError):
            await client.send("show", panel="K-1", title="t", file="/x", root="/")
    finally:
        await client.close()


async def test_running_follows_the_helper(tmp_path):
    client = build(tmp_path)
    assert client.running is False
    await client.send("show", panel="K-1", title="t", file="/x", root="/")
    assert client.running is True
    await client.close()
    assert client.running is False


async def test_a_command_returns_while_an_earlier_one_waits_unanswered(tmp_path):
    client = build(tmp_path)
    try:
        await client.send("show", panel="K-2", title="t", file="/x", root="/")
        hung = asyncio.create_task(
            client.send("show", panel="K-1", title="hang", file="/x", root="/")
        )
        event = await asyncio.wait_for(client.send("release", panel="K-2"), 0.25)
        assert event.event == "hidden"
        assert not hung.done()
        with pytest.raises(TimeoutError):
            await hung
    finally:
        await client.close()


async def test_a_late_timeout_leaves_a_fresh_helper_alone(tmp_path):
    client = build(tmp_path)
    try:
        await client.send("show", panel="K-1", title="t", file="/x", root="/")
        old = client._process
        with pytest.raises(TimeoutError):
            await client.send("show", panel="K-1", title="hang", file="/x", root="/")
        event = await client.send("show", panel="K-1", title="t", file="/x", root="/")
        assert event.event == "shown"
        assert client._process is not old
        assert client.running is True
    finally:
        await client.close()


async def test_close_quits_the_helper(tmp_path):
    client = build(tmp_path)
    await client.send("show", panel="K-1", title="t", file="/x", root="/")
    process = client._process
    await client.close()
    assert process.returncode == 0


async def test_a_send_cancelled_while_the_helper_starts_stops_it_and_the_next_starts_fresh(
    tmp_path,
):
    client = build(tmp_path, mode="silent")
    first = asyncio.create_task(client.send("show", panel="K-1", title="t", file="/x", root="/"))
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(asyncio.shield(first), 0.5)
    process = client._process
    assert process is not None
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert client._process is None
    assert client.running is False
    assert process.returncode is not None
    client._command = [sys.executable, str(FAKE), "--mode=normal", "760", "560"]
    try:
        event = await client.send("show", panel="K-1", title="t", file="/x", root="/")
        assert event.event == "shown"
        assert client.displays == 1
    finally:
        await client.close()
