from pydantic import BaseModel

from jarvis.turns.turn_calibration import TurnCalibration


class CalibrationReport(BaseModel):
    """The outcome of one calibration run.

    `n_pauses` counts the usable pauses and `n_resumed` their holds and false commits;
    `calibration` is the written calibration, or None when the log held too few samples.
    """

    n_pauses: int
    n_resumed: int
    calibration: TurnCalibration | None
