from importlib.util import find_spec
from pathlib import Path

import numpy as np
import onnxruntime

from jarvis.audio.mic_stream import SAMPLE_RATE

CONTEXT_SAMPLES = 64


class VadModel:
    """Silero VAD on onnxruntime with one intra-op and one inter-op thread.

    Each call scores one 512-sample block at 16 kHz and carries the recurrent state and the last
    64 samples into the next call.
    """

    def __init__(self):
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        path = Path(find_spec("silero_vad").origin).parent / "data" / "silero_vad.onnx"
        self._session = onnxruntime.InferenceSession(
            str(path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self._sample_rate = np.array(SAMPLE_RATE, dtype=np.int64)
        self.reset()

    def probability(self, block: np.ndarray) -> float:
        """Returns the speech probability of `block`, 512 float32 samples at 16 kHz."""
        samples = np.concatenate([self._context, block])[np.newaxis]
        prob, self._state = self._session.run(
            None, {"input": samples, "state": self._state, "sr": self._sample_rate}
        )
        self._context = block[-CONTEXT_SAMPLES:]
        return float(prob[0, 0])

    def reset(self):
        """Clears the recurrent state and the sample context."""
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros(CONTEXT_SAMPLES, dtype=np.float32)
