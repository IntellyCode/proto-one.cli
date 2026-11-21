from pathlib import Path

import numpy as np
import sherpa_onnx

SAMPLE_RATE = 16000
POOL_SAMPLES = 2 * SAMPLE_RATE
MODEL_FILE = "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
SPEAKER_REPO = "csukuangfj/speaker-embedding-models"
SPEAKER_REVISION = "a8055d6daef723a6a4ecf4de233708575bf4994f"
# Source: Hugging Face csukuangfj/speaker-embedding-models at commit SPEAKER_REVISION.
MODEL_URL = f"https://huggingface.co/{SPEAKER_REPO}/resolve/{SPEAKER_REVISION}/{MODEL_FILE}"
SPEAKER_SHA256 = "98daf9bcf1c8abf3db374fec4c27a5eda7c58705bb3f180d057b085a72a88bb5"


class SpeakerEmbedder:
    """The CAM++ speaker embedding model, run through sherpa-onnx on the CPU.

    `embed` maps 16 kHz mono float32 samples to a unit vector of 512 values. The model pools its
    frames over windows of `POOL_SAMPLES`, and `embed` repeats the samples cyclically up to a whole
    number of windows.
    """

    def __init__(self, model_path: Path, num_threads: int = 1) -> None:
        config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(model_path), num_threads=num_threads
        )
        self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)

    def embed(self, samples: np.ndarray) -> np.ndarray:
        """Returns the unit speaker embedding of 16 kHz float32 `samples`."""
        windows = -(-len(samples) // POOL_SAMPLES)
        stream = self._extractor.create_stream()
        stream.accept_waveform(
            sample_rate=SAMPLE_RATE, waveform=np.resize(samples, windows * POOL_SAMPLES)
        )
        stream.input_finished()
        vector = np.asarray(self._extractor.compute(stream), dtype=np.float32)
        return vector / np.linalg.norm(vector)
