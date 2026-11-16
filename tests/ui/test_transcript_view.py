from textual.app import App, ComposeResult

from jarvis.ui.transcript_view import LABEL_WIDTH, TranscriptView

LONG = "word " * 40


class Host(App[None]):
    """Mounts one transcript pane."""

    def compose(self) -> ComposeResult:
        """Yields the pane."""
        yield TranscriptView(id="transcript")


async def test_a_long_turn_wraps_under_its_words():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_turn("Denis", LONG)
        view.add_turn("Angela", "short")
        await pilot.pause()
        rows = ["".join(segment.text for segment in strip).rstrip() for strip in view.lines]
    assert len(rows) > 3
    assert rows[0].startswith("Denis")
    assert all(len(row) <= 60 for row in rows)
    assert all(row.startswith(" " * LABEL_WIDTH) for row in rows[1 : len(rows) - 1])
    assert rows[-1].startswith("Angela")
    assert view.printed[0].startswith("Denis: word")


async def test_relabel_redraws_every_line_of_a_corrected_turn():
    app = Host()
    async with app.run_test(size=(60, 20)) as pilot:
        view = app.query_one(TranscriptView)
        view.add_turn("Guest 3", "first", "t1")
        view.add_turn("Jarvis", "reply", "t2")
        view.add_turn("Guest 3", "second", "t3")
        view.add("[task] note", dim=True)
        view.relabel(["t1", "t3"], "Denis")
        await pilot.pause()
    assert view.printed == ["Denis: first", "Jarvis: reply", "Denis: second", "[task] note"]
