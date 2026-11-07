from rich.console import Group, RenderableType
from rich.text import Text

from jarvis.ui.brain_state import BrainState
from jarvis.ui.palette import BRASS
from jarvis.ui.plate_view import PlateView


class PulseView(PlateView):
    """The pulse page: the heartbeat ticks of the session."""

    def draw(self, state: BrainState) -> RenderableType:
        """Returns the pulse page drawn from `state`."""
        return Group(
            self.heading("Pulse", "view only · this session"),
            Text(),
            self.heading("Ticks"),
            self.table(["time", "page", "outcome", "summary"], tick_rows(state), accent=2,
                       color=BRASS),
        )


def tick_rows(state: BrainState) -> list[tuple[str, str, str, str]]:
    """Returns one row per heartbeat tick, the latest first."""
    return [
        (PlateView.clock(beat.ts), beat.page or "—", beat.outcome, beat.summary or "")
        for beat in reversed(state.beats)
    ]
