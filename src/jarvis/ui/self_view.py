from rich.console import Group, RenderableType
from rich.text import Text

from jarvis.ui.brain_state import BrainState
from jarvis.ui.palette import INK_DIM
from jarvis.ui.plate_view import PlateView


class SelfView(PlateView):
    """The self page: the sealed constitution and the character's quiet state."""

    def draw(self, state: BrainState) -> RenderableType:
        """Returns the self page."""
        return Group(
            self.heading("Self", "view only · constitution sealed"),
            Text(),
            Text("The character appraises each conversation after it ends.", style=INK_DIM),
        )
