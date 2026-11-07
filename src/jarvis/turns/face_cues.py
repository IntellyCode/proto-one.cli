import numpy as np

from jarvis.contracts import FaceFrame
from jarvis.turns.face_summary import FaceSummary

WINDOW_MS = 500
ABSENT = FaceSummary(
    face_present=False,
    gaze=None,
    gaze_returned_to_agent=False,
    jaw_open=None,
    brow_lowerer_slope=None,
)


class FaceCues:
    """Summarises the face frames of the last 500 ms before `now` for the fusion rule."""

    def summarize(self, frames: list[FaceFrame], now: float) -> FaceSummary:
        """Returns the cues of the frames with a face stamped within the window before `now`.

        A window without a face frame yields a summary with `face_present=False` and no cues.
        """
        faces = [f for f in frames if f.face_present and now - f.ts <= WINDOW_MS / 1000]
        if not faces:
            return ABSENT
        gaze = faces[-1].gaze
        earlier = [f.gaze for f in faces[:-1] if f.gaze is not None]
        jaws = [f.jaw_open for f in faces if f.jaw_open is not None]
        brows = [(f.ts, f.brow_lowerer) for f in faces if f.brow_lowerer is not None]
        return FaceSummary(
            face_present=True,
            gaze=gaze,
            gaze_returned_to_agent=gaze == "agent" and any(g != "agent" for g in earlier),
            jaw_open=float(np.mean(jaws)) if jaws else None,
            brow_lowerer_slope=_slope(brows),
        )


def _slope(points: list[tuple[float, float]]) -> float | None:
    if len(points) < 2:
        return None
    ts, values = np.array(points).T
    spread = np.square(ts - ts.mean()).sum()
    if spread == 0.0:
        return None
    return float(((ts - ts.mean()) * (values - values.mean())).sum() / spread)
