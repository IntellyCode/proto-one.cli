"""Voice activity stand-in: speech is a loud block."""

import numpy as np


class Vad:
    """Plays Silero."""

    def probability(self, block) -> float:
        """1.0 for a loud block."""
        return 1.0 if np.abs(block).max() > 0.1 else 0.0

    def reset(self):
        """Holds no state."""
