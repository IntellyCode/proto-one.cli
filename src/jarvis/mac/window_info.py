from pydantic import BaseModel


class WindowInfo(BaseModel):
    """The front app and its front window.

    The app's name and bundle id, its pid, the window's title, number and bounds in global
    points. `layer`, `sharing` (the window's sharing state) and `on_screen` are the window
    list's values for the window, None when the app shows no window.
    """

    app: str
    bundle_id: str
    pid: int
    title: str
    window_id: int | None
    bounds: tuple[float, float, float, float] | None
    layer: int | None = None
    sharing: int | None = None
    on_screen: bool | None = None
