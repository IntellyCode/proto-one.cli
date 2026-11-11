from typing import NamedTuple

import numpy as np


class Run(NamedTuple):
    """One run of a single voice: its span in seconds from the segment start and its embedding."""

    start_s: float
    end_s: float
    vector: np.ndarray
