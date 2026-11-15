"""One audio engine running voice processing for capture and playback."""

from collections.abc import Callable
from typing import Any

from loguru import logger

from jarvis.audio.avfaudio import AVAudioEngine, AVAudioFormat, AVAudioPlayerNode
from jarvis.audio.player_output_stream import PlayerOutputStream
from jarvis.audio.tap_input_stream import TapInputStream

OUTPUT_SAMPLE_RATE = 24000.0
DUCKING = (True, 10)


class VoiceProcessingEngine:
    """An `AVAudioEngine` whose input and output carry voice processing.

    `start` enables voice processing on the input node, runs the engine's player node into the
    main mixer as 24 kHz mono, and starts the engine. `input_stream` returns a `TapInputStream`
    on the input node at its output rate; `output_stream` returns a `PlayerOutputStream` on the
    player node whose close stops the engine. A raise from `start` stops the engine and disables
    voice processing before the exception propagates.
    """

    def __init__(self):
        self._engine: Any = None
        self._node: Any = None
        self._player: Any = None
        self._format: Any = None
        self._input_rate: float | None = None

    def start(self):
        """Creates the engine, enables voice processing and starts it."""
        engine = AVAudioEngine.alloc().init()
        enabled = False
        try:
            node = engine.inputNode()
            if not node.setVoiceProcessingEnabled_error_(True, None):
                raise RuntimeError("voice processing failed to start")
            enabled = True
            node.setVoiceProcessingOtherAudioDuckingConfiguration_(DUCKING)
            player = AVAudioPlayerNode.alloc().init()
            engine.attachNode_(player)
            format = AVAudioFormat.alloc().initStandardFormatWithSampleRate_channels_(
                OUTPUT_SAMPLE_RATE, 1
            )
            engine.connect_to_format_(player, engine.mainMixerNode(), format)
            engine.prepare()
            if not engine.startAndReturnError_(None):
                raise RuntimeError("audio engine failed to start")
            output = node.outputFormatForBus_(0)
        except Exception:
            engine.stop()
            if enabled:
                node.setVoiceProcessingEnabled_error_(False, None)
            self._engine = self._node = self._player = self._format = self._input_rate = None
            raise
        self._engine, self._node, self._player, self._format = engine, node, player, format
        self._input_rate = output.sampleRate()
        logger.info(
            "Voice processing at {} Hz across {} channels",
            output.sampleRate(),
            output.channelCount(),
        )

    def input_stream(
        self,
        *,
        samplerate: float,
        blocksize: int,
        device: str | int | None,
        channels: int,
        dtype: str,
        callback: Callable[..., None],
    ) -> TapInputStream:
        """Returns an input stream on the engine's input node.

        Args:
            samplerate: Requested stream rate; the node's output rate maps to 16 kHz.
            blocksize: Requested block size in frames.
            device: Requested device; voice processing runs on the system default devices.
            channels: Requested channel count.
            dtype: Requested sample type.
            callback: Receives each resampled chunk.

        Returns:
            A stream delivering 16 kHz mono float32 chunks.
        """
        return TapInputStream(self._node, self._input_rate, callback)

    def output_stream(
        self,
        *,
        samplerate: float,
        blocksize: int,
        device: str | int | None,
        channels: int,
        dtype: str,
        callback: Callable[..., None],
    ) -> PlayerOutputStream:
        """Returns an output stream on the engine's player node.

        Args:
            samplerate: Requested stream rate; playback runs at 24 kHz.
            blocksize: Frames per scheduled buffer.
            device: Requested device; voice processing runs on the system default devices.
            channels: Requested channel count.
            dtype: Requested sample type.
            callback: Fills each buffer.

        Returns:
            A stream filling buffers of `blocksize` frames from `callback`.
        """
        return PlayerOutputStream(
            self._player, self._format, blocksize, callback, self._engine.stop
        )
