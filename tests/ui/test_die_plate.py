from textual.app import App, ComposeResult

from jarvis.ui.brain_state import BrainState
from jarvis.ui.die_plate import DiePlate


class PlateApp(App):
    """A minimal app holding one plate, recording its selection and open messages."""

    def __init__(self):
        super().__init__()
        self.selected: list[str] = []
        self.opened: list[str] = []
        self.plate = DiePlate(BrainState(), 30, id="plate")

    def compose(self) -> ComposeResult:
        """Yields the plate."""
        yield self.plate

    def on_die_plate_selected(self, event: DiePlate.Selected):
        """Records the selected function."""
        self.selected.append(event.function)

    def on_die_plate_opened(self, event: DiePlate.Opened):
        """Records the opened function."""
        self.opened.append(event.function)


async def test_the_plate_selects_the_responder_at_start():
    app = PlateApp()
    async with app.run_test(size=(120, 40)):
        assert app.plate.selected == "responder"


async def test_an_arrow_moves_the_selection_to_the_nearest_block_in_that_direction():
    app = PlateApp()
    async with app.run_test(size=(120, 40)) as pilot:
        app.plate.focus()
        await pilot.pause()
        start = app.plate.geometry().anchor["responder"]
        await pilot.press("right")
        await pilot.pause()
        assert app.plate.selected != "responder"
        new_col, _ = app.plate.geometry().anchor[app.plate.selected]
        assert new_col > start[0]
        assert app.selected[-1] == app.plate.selected


async def test_an_arrow_with_no_block_beyond_keeps_the_selection():
    app = PlateApp()
    async with app.run_test(size=(120, 40)) as pilot:
        app.plate.focus()
        await pilot.pause()
        leftmost = min(
            app.plate.geometry().anchor, key=lambda f: app.plate.geometry().anchor[f][0]
        )
        app.plate.select(leftmost)
        await pilot.pause()
        before = app.plate.selected
        before_messages = list(app.selected)
        await pilot.press("left")
        await pilot.pause()
        assert app.plate.selected == before
        assert app.selected == before_messages


async def test_enter_opens_the_selected_block():
    app = PlateApp()
    async with app.run_test(size=(120, 40)) as pilot:
        app.plate.focus()
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert app.opened == ["responder"]


async def test_a_click_on_a_block_opens_its_function():
    app = PlateApp()
    async with app.run_test(size=(120, 40)) as pilot:
        col, row = app.plate.geometry().anchor["responder"]
        assert app.plate.geometry().cell_fn[row][col] == "responder"
        await pilot.click(app.plate, offset=(col, row))
        await pilot.pause()
        assert app.opened == ["responder"]


async def test_a_resize_rebuilds_the_geometry():
    app = PlateApp()
    async with app.run_test(size=(120, 40)) as pilot:
        first = app.plate.geometry()
        await pilot.resize_terminal(80, 24)
        app.refresh()
        await app.screen.wait_for_refresh()
        second = app.plate.geometry()
        assert (first.cols, first.rows) != (second.cols, second.rows)
