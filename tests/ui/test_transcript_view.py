import pytest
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


SYSTEM = "[sleep_agent] 2 fact.add, 1 episode.add, 3 lesson.add, 1 personality.revise, 4 gist.add"


@pytest.mark.parametrize("columns", [120, 80])
async def test_a_system_line_written_while_the_pane_is_hidden_wraps_as_words(columns):
    app = Host()
    async with app.run_test(size=(columns, 20)) as pilot:
        view = app.query_one(TranscriptView)
        await pilot.pause()
        view.display = False
        await pilot.pause()
        view.add(SYSTEM)
        view.add_turn("Denis", "short")
        view.display = True
        await pilot.pause()
        rows = ["".join(segment.text for segment in strip).rstrip() for strip in view.lines]
    assert rows[0].startswith("[sleep_agent] 2 fact.add")
    assert " ".join(rows[:-1]).split() == SYSTEM.split()
    assert all(len(row) <= columns for row in rows)
    assert rows[-1].startswith("Denis")
