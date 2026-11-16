from pydantic import BaseModel


class SafariTab(BaseModel):
    """One Safari tab: its window's id, its index in that window, title and URL.

    `current` is true for the tab its window shows. `ref` names the tab as `window:tab`, the form
    every Safari tool takes.
    """

    window: int
    tab: int
    title: str = ""
    url: str = ""
    current: bool = False

    @property
    def ref(self) -> str:
        """Returns the tab as `window:tab`."""
        return f"{self.window}:{self.tab}"
