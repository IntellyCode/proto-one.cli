import numpy as np
import soundfile

from jarvis.audio.echo_dump import EchoDump


def test_the_dump_thread_joins_the_blocks_and_writes_three_wavs(tmp_path):
    dump = EchoDump(tmp_path)
    block = (np.ones(160, np.float32), np.zeros(160, np.float32), np.full(160, 0.5, np.float32))
    dump.write([block, block])
    while not any(tmp_path.glob("*/cleaned.wav")):
        pass
    folder = next(tmp_path.iterdir())
    assert soundfile.read(folder / "near.wav")[0].shape == (320,)
