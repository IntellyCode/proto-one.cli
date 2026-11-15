from pydantic import BaseModel

from jarvis.panel.panel_command import PanelKind


class ShownPanel(BaseModel):
    """One task's panel: the content it holds, where that content lives and whether it shows.

    `label` is the core name or task id the title bar carries. `source` is the absolute path of
    the content file and `page` the absolute path the panel loads. `shown_ts` is the moment of the
    task's latest show; `visible` reports the panel on the owner's screen, and `closed_ts` holds
    the moment the owner closed it. `frame` is the content rectangle `[x, y, width, height]` the
    helper reported when the panel last left the screen, empty before that; a `show` sends it,
    and `panel.json` keeps it.
    """

    task_id: str
    title: str
    label: str
    kind: PanelKind
    source: str
    page: str
    shown_ts: float
    visible: bool
    closed_ts: float | None
    frame: list[float] = []
