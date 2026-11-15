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
