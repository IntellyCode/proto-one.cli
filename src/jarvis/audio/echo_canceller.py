import numpy as np
from livekit import rtc

FRAME = 160
RATE = 16_000


class EchoCanceller:
    """WebRTC AEC3 through one livekit `AudioProcessingModule` for the whole run.

    The module runs the high-pass filter, with echo cancellation set by `echo_cancellation`,
    noise suppression set by `noise_suppression`, gain control off and a stream delay hint of 0,
    so AEC3 estimates the delay itself. With echo cancellation off the module passes the near end
    through its high-pass filter and noise suppression. `process` feeds 10 ms frames of 16 kHz
    mono audio, the far-end frame first, and returns the cleaned near end. The module keeps its
    adapted state across calls.
    """

    def __init__(self, noise_suppression: bool, echo_cancellation: bool):
        self._module = rtc.AudioProcessingModule(
            echo_cancellation=echo_cancellation,
            noise_suppression=noise_suppression,
            high_pass_filter=True,
            auto_gain_control=False,
        )
        self._module.set_stream_delay_ms(0)

    def process(self, near16k: np.ndarray, far16k: np.ndarray) -> np.ndarray:
        """Returns `near16k` with the echo of `far16k` removed.

        Args:
            near16k: Microphone samples, 16 kHz mono float32, a multiple of `FRAME` long.
            far16k: The samples played over the same span, the same length.

        Returns:
            The cleaned microphone samples, 16 kHz mono float32, the same length.
        """
        near = _to_int16(near16k)
        far = _to_int16(far16k)
        out = np.empty(len(near), np.int16)
        for start in range(0, len(near), FRAME):
            span = slice(start, start + FRAME)
            far_frame = rtc.AudioFrame(far[span].tobytes(), RATE, 1, FRAME)
            near_frame = rtc.AudioFrame(near[span].tobytes(), RATE, 1, FRAME)
            self._module.process_reverse_stream(far_frame)
            self._module.process_stream(near_frame)
            out[span] = np.frombuffer(near_frame.data, dtype=np.int16)
        return out.astype(np.float32) / 32768.0


def _to_int16(samples: np.ndarray) -> np.ndarray:
    return np.round(np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
