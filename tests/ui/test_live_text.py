from textual.app import App, ComposeResult

from jarvis.ui.live_text import LiveText
from jarvis.ui.palette import BRASS, INK, WARM

BRASS_RGB = tuple(int(BRASS[i : i + 2], 16) for i in (1, 3, 5))


class LiveApp(App):
    """A minimal app mounting one `LiveText`."""

    def compose(self) -> ComposeResult:
        """Yields the live text widget."""
        yield LiveText(id="live")


async def test_show_reports_a_change_in_the_number_of_rows():
    app = LiveApp()
    async with app.run_test(size=(80, 24)):
        live = app.query_one(LiveText)
        one = [[("", "hi")]]
        two = [[("", "hi")], [("bold", "there")]]
        assert live.show("You", WARM, INK, one) is True
        assert live.show("You", WARM, INK, one) is False
        assert live.show("You", WARM, INK, two) is True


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


async def test_a_correction_draws_in_bold_brass():
    app = LiveApp()
    async with app.run_test(size=(80, 24)):
        live = app.query_one(LiveText)
        live.show("You", WARM, INK, [[("correction", "fixed")]])
        assert any(
            getattr(span.style, "bold", False)
            and getattr(span.style, "foreground", None) is not None
            and span.style.foreground.rgb == BRASS_RGB
            for span in live.render().spans
        )
