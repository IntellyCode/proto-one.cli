from rich.console import Group, RenderableType
from rich.text import Text

from jarvis.ui.brain_state import BrainState
from jarvis.ui.palette import BRASS
from jarvis.ui.plate_view import PlateView


class MemoryView(PlateView):
    """The memory page: the ids injected into the last turn and the session's passes."""

    def draw(self, state: BrainState) -> RenderableType:
        """Returns the memory page drawn from `state`."""
        return Group(
            self.heading("Memory", "view only · this session"),
            Text(),
            self.heading("Recalled for the last turn", f"turn {state.turns}"),
            self.table(["id"], recalled_rows(state), accent=0, color=BRASS),
            Text(),
            self.heading("Maintenance passes"),
            self.table(["time", "role", "summary", "usd"], pass_rows(state), accent=1),
        )


def recalled_rows(state: BrainState) -> list[tuple[str]]:
    """Returns one row per memory id injected into the last turn."""
    return [(memory_id,) for memory_id in state.recalled]


def pass_rows(state: BrainState) -> list[tuple[str, str, str, str]]:
    """Returns one row per maintenance pass, the latest first."""
    return [
        (PlateView.clock(event.ts), event.role, event.summary,
         f"{event.cost_usd:.3f}" if event.cost_usd is not None else "—")
        for event in reversed(state.passes)
    ]
