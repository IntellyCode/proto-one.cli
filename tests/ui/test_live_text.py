from textual.app import App, ComposeResult

from jarvis.ui.live_text import LiveText
from jarvis.ui.palette import INK, WARM


class LiveApp(App):
    """A minimal app mounting one `LiveText`."""

    def compose(self) -> ComposeResult:
        """Yields the live text widget."""
        yield LiveText(id="live")


async def test_the_widget_hides_while_it_shows_no_words():
    app = LiveApp()
    async with app.run_test(size=(80, 24)):
        live = app.query_one(LiveText)
        live.show("You", WARM, INK, [])
        assert not live.display


async def test_the_label_stands_only_on_the_first_row():
    app = LiveApp()
    async with app.run_test(size=(80, 24)):
        live = app.query_one(LiveText)
        live.show("You", WARM, INK, [[("", "hi")], [("", "there")]])
        assert str(live.render()).count("You") == 1
