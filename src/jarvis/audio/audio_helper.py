import gc
import sys
import traceback
from collections.abc import Callable
from typing import Any

import numpy as np
import sounddevice as sd

from jarvis.audio.duplex_child import ANOMALY_RECORD, FRAME_RECORD, PLAY_RATE, DuplexChild
from jarvis.audio.echo_canceller import RATE, EchoCanceller
from jarvis.audio.echo_reset import EchoReset
from jarvis.audio.stream_guard import StreamGuard
from jarvis.audio.two_stream_child import TwoStreamChild
from jarvis.helpers.helper_channel import HelperChannel
from jarvis.helpers.sample_ring import SampleRing

MIC_BLOCK = 512


def attach_rings(spec: dict[str, Any]) -> tuple[SampleRing, ...]:
    """Attaches the `play`, `frames`, `anomalies` and `cue` rings the spec names, in that order."""
    return tuple(
        SampleRing.attach(spec[key]["name"], spec[key]["capacity"], dtype)
        for key, dtype in (
            ("play", np.float32),
            ("frames", FRAME_RECORD),
            ("anomalies", ANOMALY_RECORD),
            ("cue", np.float32),
        )
    )


def main() -> None:
    """Runs the audio helper: Jarvis's speaker and microphone until Jarvis closes it.

    The spec names the four rings (`play`, `frames`, `anomalies`, `cue`, each with its capacity),
    the devices, the blocksize, the duplex stream's `latency`, `echo_cancel`, `noise_suppression`
    and the wake descriptor. The helper attaches the rings and opens one duplex `sounddevice.Stream`
    at 24 kHz on a `DuplexChild` behind a `StreamGuard`, reporting ready with mode `duplex`. Each
    child runs on its own `EchoReset`, which holds the live `EchoCanceller` and a spare built ahead
    of time, and renews the canceller at the first reply after an audio slip. When PortAudio refuses
    the duplex stream, it opens an output stream at 24 kHz and an input stream at 16 kHz on a
    `TwoStreamChild`, each behind its own guard, and reports ready with mode `separate` and the
    duplex error as `reason`; when PortAudio refuses those too, it reports `failed` with both errors
    and exits 1. Then it freezes and disables the garbage collector and runs until stdin closes,
    when it closes the guards and the streams. Any other exception reports `error` with the
    traceback and exits 1.
    """
    channel = HelperChannel()
    try:
        spec = channel.read_spec()
        play, frames, anomalies, cue = attach_rings(spec)
        try:
            guards, streams = _open_duplex(spec, play, frames, anomalies, cue, channel)
            channel.ready(mode="duplex")
        except (sd.PortAudioError, ValueError) as duplex_error:
            try:
                guards, streams = _open_separate(spec, play, frames, anomalies, cue, channel)
            except (sd.PortAudioError, ValueError) as separate_error:
                channel.failed(
                    f"duplex stream: {duplex_error}; separate streams: {separate_error}"
                )
                sys.exit(1)
            channel.ready(mode="separate", reason=str(duplex_error))
        gc.collect()
        gc.freeze()
        gc.disable()
        channel.wait_closed()
        for guard in guards:
            guard.close()
        for stream in streams:
            stream.stop()
            stream.close()
    except Exception:
        channel.error(traceback.format_exc())
        sys.exit(1)


def _echo(spec: dict[str, Any], rate: int, on_swap: Callable[[], None]) -> EchoReset:
    noise_suppression, echo_cancel = spec["noise_suppression"], spec["echo_cancel"]
    return EchoReset(lambda: EchoCanceller(noise_suppression, echo_cancel), rate, on_swap)


def _open_duplex(
    spec: dict[str, Any],
    play: SampleRing,
    frames: SampleRing,
    anomalies: SampleRing,
    cue: SampleRing,
    channel: HelperChannel,
) -> tuple[list[StreamGuard], list[Any]]:
    echo = _echo(spec, PLAY_RATE, lambda: child.swapped())
    child = DuplexChild(play, frames, anomalies, cue, echo, channel.wake)
    guard = StreamGuard(child.callback, channel.error)
    options: dict[str, Any] = {}
    if spec["latency"] is not None:
        options["latency"] = spec["latency"]
    stream = sd.Stream(
        samplerate=PLAY_RATE,
        blocksize=spec["blocksize"],
        device=(spec["input_device"], spec["output_device"]),
        channels=(1, 1),
        dtype="float32",
        callback=guard.callback,
        finished_callback=guard.finished,
        **options,
    )
    try:
        stream.start()
    except sd.PortAudioError:
        guard.close()
        stream.close()
        raise
    return [guard], [stream]


def _open_separate(
    spec: dict[str, Any],
    play: SampleRing,
    frames: SampleRing,
    anomalies: SampleRing,
    cue: SampleRing,
    channel: HelperChannel,
) -> tuple[list[StreamGuard], list[Any]]:
    echo = _echo(spec, RATE, lambda: child.swapped())
    child = TwoStreamChild(play, frames, anomalies, cue, echo, channel.wake)
    speaker = StreamGuard(child.play_callback, channel.error)
    microphone = StreamGuard(child.hear_callback, channel.error)
    output = sd.OutputStream(
        samplerate=PLAY_RATE,
        blocksize=spec["blocksize"],
        device=spec["output_device"],
        channels=1,
        dtype="float32",
        callback=speaker.callback,
        finished_callback=speaker.finished,
    )
    try:
        stream = sd.InputStream(
            samplerate=RATE,
            blocksize=MIC_BLOCK,
            device=spec["input_device"],
            channels=1,
            dtype="float32",
            callback=microphone.callback,
            finished_callback=microphone.finished,
        )
    except sd.PortAudioError:
        output.close()
        raise
    guards, streams = [speaker, microphone], [output, stream]
    try:
        for opened in streams:
            opened.start()
    except sd.PortAudioError:
        for guard in guards:
            guard.close()
        for opened in streams:
            opened.close()
        raise
    return guards, streams


if __name__ == "__main__":
    main()
