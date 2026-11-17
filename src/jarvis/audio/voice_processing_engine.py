"""One audio engine running voice processing for capture and playback."""

import threading
from collections.abc import Callable
from typing import Any

from loguru import logger

from jarvis.audio.avfaudio import AVAudioEngine, AVAudioFormat, AVAudioPlayerNode
from jarvis.audio.player_output_stream import PlayerOutputStream
from jarvis.audio.tap_input_stream import TapInputStream
from jarvis.audio.tap_watchdog import TapWatchdog

OUTPUT_SAMPLE_RATE = 24000.0
DUCKING_LEVELS = {"default": 0, "min": 10, "mid": 20, "max": 30}


class VoiceProcessingEngine:
    """An `AVAudioEngine` whose input and output carry voice processing.

    `start` touches the output node and the main mixer, enables voice processing on the input
    node with automatic gain control set to `agc`, runs the engine's player node into the main
    mixer as 24 kHz mono, and starts the engine. The other-audio ducking configuration is set
    before the engine starts, and the start line logs the configuration the node reads back after
    the start. `input_stream` returns a `TapInputStream` on
    the input node at its output rate; `output_stream` returns a `PlayerOutputStream` on the
    player node whose close stops the engine. A raise from `start` stops the engine and
    disables voice processing before the exception propagates.

    The input stream carries a `TapWatchdog` of `tap_timeout_s` seconds. A first stall logs a
    warning and rebuilds the engine: it stops, turns voice processing off, starts a fresh engine
    as `start` does, and moves the input stream and the output stream onto it. A second stall
    in a row, or a raise during the rebuild, logs an error and calls `on_silent`. The output
    stream's close marks the engine closed under the lock that a rebuild holds, so a rebuild
    that begins after the close builds nothing and one in progress finishes before the close
    stops the engine it built; the close with no engine is a no-op.
    """

    def __init__(
        self,
        ducking: str,
        advanced: bool,
        agc: bool,
        tap_timeout_s: float,
        on_silent: Callable[[], None],
    ):
        self._ducking: tuple[bool, int] = (advanced, DUCKING_LEVELS[ducking])
        self._agc = agc
        self._tap_timeout_s = tap_timeout_s
        self._on_silent = on_silent
        self._lock = threading.Lock()
        self._closed = False
        self._input: TapInputStream | None = None
        self._output: PlayerOutputStream | None = None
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
            engine.outputNode()
            engine.mainMixerNode()
            node = engine.inputNode()
            ok, error = node.setVoiceProcessingEnabled_error_(True, None)
            if not ok:
                raise RuntimeError(
                    f"voice processing failed to start: {error.domain()} {error.code()}"
                )
            enabled = True
            node.setVoiceProcessingOtherAudioDuckingConfiguration_(self._ducking)
            node.setVoiceProcessingAGCEnabled_(self._agc)
            player = AVAudioPlayerNode.alloc().init()
            engine.attachNode_(player)
            format = AVAudioFormat.alloc().initStandardFormatWithSampleRate_channels_(
                OUTPUT_SAMPLE_RATE, 1
            )
            engine.connect_to_format_(player, engine.mainMixerNode(), format)
            engine.prepare()
            ok, error = engine.startAndReturnError_(None)
            if not ok:
                raise RuntimeError(
                    f"audio engine failed to start: {error.domain()} {error.code()}"
                )
            ducking = node.voiceProcessingOtherAudioDuckingConfiguration()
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
            "Voice processing at {} Hz across {} channels, ducking (advanced, level) {}",
            output.sampleRate(),
            output.channelCount(),
            tuple(ducking),
        )

    def stop(self):
        """Stops the engine and turns voice processing off when an engine exists."""
        if self._engine is None:
            return
        self._engine.stop()
        self._node.setVoiceProcessingEnabled_error_(False, None)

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
        watchdog = TapWatchdog(self._tap_timeout_s, self._stalled)
        self._input = TapInputStream(self._node, self._input_rate, callback, watchdog)
        return self._input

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
        self._output = PlayerOutputStream(
            self._player, self._format, blocksize, callback, self._stop_engine
        )
        return self._output

    def _stop_engine(self):
        with self._lock:
            self._closed = True
            if self._engine is not None:
                self._engine.stop()

    def _stalled(self, count: int):
        if count > 1:
            logger.error("Microphone tap silent after the audio engine rebuild")
            self._on_silent()
            return
        with self._lock:
            if self._closed:
                return
            logger.warning(
                "Microphone tap silent {} s after start; rebuilding the audio engine",
                self._tap_timeout_s,
            )
            try:
                self._input.stop()
                self.stop()
                self.start()
                self._input.rebind(self._node, self._input_rate)
                self._input.start()
                if self._output is not None:
                    self._output.rebind(self._player, self._format)
            except Exception:
                logger.exception("Audio engine rebuild failed")
                self._on_silent()
