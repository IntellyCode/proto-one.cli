from pydantic import BaseModel


class WindowInfo(BaseModel):
    """The front app and its front window.

    The app's name and bundle id, its pid, the window's title, number and bounds in global
    points.
    """

    app: str
    bundle_id: str
    pid: int
    title: str
    window_id: int | None
    bounds: tuple[float, float, float, float] | None
