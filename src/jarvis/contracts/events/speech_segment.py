import numpy as np
from pydantic import ConfigDict

from jarvis.contracts.events.event import Event


class SpeechSegment(Event):
    """One VAD speech segment of a user utterance, published at its stop edge.

    `samples` holds the segment's 16 kHz float32 audio between `start_ts` and `end_ts`.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    utterance_id: str
    segment_id: str
    start_ts: float
    end_ts: float
    samples: np.ndarray
