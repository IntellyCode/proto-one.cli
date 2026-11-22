from typing import Literal

import numpy as np

FRAME = 160
RATE = 16000

type Backend = Literal["pywebrtc", "livekit"]


class EchoCanceller:
    """WebRTC AEC3 echo cancellation and noise suppression behind one call.

    `backend` is `pywebrtc` (the `pywebrtc-audio` wheel) or `livekit` (the `livekit` wheel's
    `AudioProcessingModule`). `cancel` feeds 10 ms frames of 16 kHz mono audio, the far-end frame
    first for each frame, with echo cancellation, noise suppression and the high-pass filter on
    and gain control off. A `delay_ms` of 0 lets AEC3 estimate the stream delay. The backend
    import runs inside `cancel`, so this module imports without the `echo` dependency group.
    """

    def __init__(self, backend: Backend):
        self.backend = backend

    def cancel(self, mic16k: np.ndarray, ref16k: np.ndarray, delay_ms: int) -> np.ndarray:
        """Returns the near end `mic16k` with the echo of the far end `ref16k` removed.

        Args:
            mic16k: Microphone samples, 16 kHz mono float32.
            ref16k: The played samples of the same span and length.
            delay_ms: Stream delay hint, 0 for AEC3's own estimate.

        Returns:
            Processed samples, 16 kHz mono float32, whole 10 ms frames long.
        """
        frames = min(len(mic16k), len(ref16k)) // FRAME
        if self.backend == "pywebrtc":
            return self._pywebrtc(mic16k, ref16k, delay_ms, frames)
        return self._livekit(mic16k, ref16k, delay_ms, frames)

    def _pywebrtc(
        self, mic16k: np.ndarray, ref16k: np.ndarray, delay_ms: int, frames: int
    ) -> np.ndarray:
        from pywebrtc_audio import AudioProcessor

        processor = AudioProcessor(
            RATE,
            1,
            echo_cancellation=True,
            noise_suppression=True,
            high_pass_filter=True,
            auto_gain_control=False,
            stream_delay_ms=delay_ms,
        )
        near = mic16k.astype(np.float32)
        far = ref16k.astype(np.float32)
        return np.concatenate(
            [
                processor.process(
                    near[i * FRAME : (i + 1) * FRAME], far[i * FRAME : (i + 1) * FRAME]
                )
                for i in range(frames)
            ]
        )

    def _livekit(
        self, mic16k: np.ndarray, ref16k: np.ndarray, delay_ms: int, frames: int
    ) -> np.ndarray:
        from livekit import rtc

        module = rtc.AudioProcessingModule(
            echo_cancellation=True,
            noise_suppression=True,
            high_pass_filter=True,
            auto_gain_control=False,
        )
        module.set_stream_delay_ms(delay_ms)
        near = _to_int16(mic16k)
        far = _to_int16(ref16k)
        out = []
        for i in range(frames):
            span = slice(i * FRAME, (i + 1) * FRAME)
            far_frame = rtc.AudioFrame(far[span].tobytes(), RATE, 1, FRAME)
            near_frame = rtc.AudioFrame(near[span].tobytes(), RATE, 1, FRAME)
            module.process_reverse_stream(far_frame)
            module.process_stream(near_frame)
            out.append(np.frombuffer(near_frame.data, dtype=np.int16))
        return np.concatenate(out).astype(np.float32) / 32768.0


def _to_int16(samples: np.ndarray) -> np.ndarray:
    return np.round(np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
