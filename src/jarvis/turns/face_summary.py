from pydantic import BaseModel

from jarvis.contracts import Gaze


class FaceSummary(BaseModel):
    """The face cues of the last 500 ms that the fusion rule reads.

    `gaze` is the latest gaze; `gaze_returned_to_agent` holds when it is `agent` after an earlier
    frame of the window looked elsewhere. `jaw_open` is the window mean and `brow_lowerer_slope`
    the least-squares slope of `brow_lowerer` in units per second.
    """

    face_present: bool
    gaze: Gaze | None
    gaze_returned_to_agent: bool
    jaw_open: float | None
    brow_lowerer_slope: float | None
