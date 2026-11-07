import time

import numpy as np
import pytest

from jarvis.audio.mic_stream import BLOCK_SIZE, SAMPLE_RATE
from jarvis.audio.vad_model import VadModel


@pytest.mark.models
def test_silence_scores_below_0_2_on_one_thread():
    model = VadModel()
    options = model._session.get_session_options()
    assert (options.intra_op_num_threads, options.inter_op_num_threads) == (1, 1)
    blocks = np.zeros((2 * SAMPLE_RATE // BLOCK_SIZE, BLOCK_SIZE), dtype=np.float32)
    started = time.perf_counter()
    probs = [model.probability(block) for block in blocks]
    elapsed_ms = (time.perf_counter() - started) * 1000 / len(blocks)
    print(f"silero: {len(blocks)} blocks, max prob {max(probs):.3f}, {elapsed_ms:.3f} ms per block")
    assert max(probs) < 0.2
