"""Output stream over an audio player node, shaped like a sounddevice output stream."""

from collections.abc import Callable
from typing import Any

from jarvis.audio.avfaudio import AVAudioPCMBuffer, channel

BUFFER_COUNT = 3


class PlayerOutputStream:
    """Playback pulled from `callback` into an `AVAudioPlayerNode`.

    `start` plays the player and schedules `BUFFER_COUNT` buffers of `blocksize` frames, each
    filled through `channel(buffer)` by `callback(outdata, blocksize, None, None)`. A buffer's
    completion handler schedules that buffer again while the stream runs. `close` stops the
    stream and the player, then runs `on_close`. `rebind` moves a running stream onto a new
    player and format with a fresh set of buffers.
    """

    def __init__(
        self,
        player: Any,
        format: Any,
        blocksize: int,
        callback: Callable[..., None],
        on_close: Callable[[], None],
    ):
        self._player = player
        self._format = format
        self._blocksize = blocksize
        self._callback = callback
        self._on_close = on_close
        self._buffers: list[Any] = []
        self._running = False

    def start(self):
        """Plays the player and schedules the first buffers."""
        self._buffers = [
            AVAudioPCMBuffer.alloc().initWithPCMFormat_frameCapacity_(
                self._format, self._blocksize
            )
            for _ in range(BUFFER_COUNT)
        ]
        self._running = True
        self._player.play()
        for buffer in self._buffers:
            self._schedule(buffer)

    def close(self):
        """Stops the player and reports the close."""
        self._running = False
        self._player.stop()
        self._on_close()

    def rebind(self, player: Any, format: Any):
        """Moves the stream onto a new player node, which plays when the stream was running."""
        running = self._running
        self._running = False
        self._player = player
        self._format = format
        self._buffers = []
        if running:
            self.start()

    def _schedule(self, buffer: Any):
        buffer.setFrameLength_(self._blocksize)
        self._callback(channel(buffer).reshape(-1, 1), self._blocksize, None, None)
        self._player.scheduleBuffer_completionHandler_(buffer, lambda: self._complete(buffer))

    def _complete(self, buffer: Any):
        if self._running and buffer in self._buffers:
            self._schedule(buffer)
