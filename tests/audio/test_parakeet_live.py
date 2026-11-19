import os
import queue
import time
from pathlib import Path

import pytest
import soundfile
from huggingface_hub import snapshot_download

from jarvis.audio.mic_stream import SAMPLE_RATE
from jarvis.audio.streaming_transcriber import StreamingTranscriber


@pytest.mark.models
@pytest.mark.skipif("JARVIS_TEST_WAV" not in os.environ, reason="JARVIS_TEST_WAV is unset")
def test_transcribes_the_test_wav():
    audio, rate = soundfile.read(os.environ["JARVIS_TEST_WAV"], dtype="float32")
    assert rate == SAMPLE_RATE
    model_dir = Path(snapshot_download("mlx-community/parakeet-tdt-0.6b-v3"))
    transcriber = StreamingTranscriber(model_dir, 0.5, (256, 256))
    partials: queue.Queue = queue.Queue()
    transcriber.start(
        lambda text, words, tokens, audio_end_ts: partials.put((time.perf_counter(), text))
    )
    try:
        transcriber.begin("U-live", 1000.0)
        started = time.perf_counter()
        transcriber.feed(audio)
        received = []
        while True:
            try:
                received.append(partials.get(timeout=5.0))
            except queue.Empty:
                if transcriber._jobs.qsize() == 0:
                    break
                raise
        streamed_s = received[-1][0] - started
        started = time.perf_counter()
        final = transcriber.final(audio, 1000.0).result(timeout=30.0)
        final_s = time.perf_counter() - started
    finally:
        transcriber.stop()
    print(f"audio {len(audio) / SAMPLE_RATE:.2f} s, {len(received)} partials in {streamed_s:.2f} s")
    print(f"last partial: {received[-1][1]!r}")
    print(f"final in {final_s:.3f} s: {final.text!r}")
    print(f"words: {[(w.text, round(w.start_ts - 1000.0, 2)) for w in final.words]}")
    assert final.text
    assert final.words[0].start_ts >= 1000.0
