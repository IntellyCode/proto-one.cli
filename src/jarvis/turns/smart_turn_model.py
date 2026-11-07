from pathlib import Path

import numpy as np
import onnxruntime

from jarvis.turns.whisper_log_mel import WhisperLogMel

MODEL_FILE = "smart-turn-v3.2-cpu.onnx"


class SmartTurnModel:
    """Smart Turn v3.2 end-of-turn classifier on onnxruntime.

    The session runs sequentially with `threads` intra-op threads and one inter-op thread. The
    model's output is the sigmoid of its logit: the probability that the speaker has finished.
    """

    def __init__(self, path: Path, threads: int):
        options = onnxruntime.SessionOptions()
        options.execution_mode = onnxruntime.ExecutionMode.ORT_SEQUENTIAL
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.graph_optimization_level = onnxruntime.GraphOptimizationLevel.ORT_ENABLE_ALL
        self._session = onnxruntime.InferenceSession(
            str(path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self._log_mel = WhisperLogMel()

    def probability(self, audio: np.ndarray) -> float:
        """Returns the end-of-turn probability of the last 8 s of 16 kHz float32 `audio`."""
        features = self._log_mel(audio)[np.newaxis]
        (output,) = self._session.run(None, {"input_features": features})
        return float(output[0, 0])
