"""The room: one clock that pulls the speaker and feeds the microphone."""

import asyncio
import time
from types import SimpleNamespace

import numpy as np

from jarvis.audio.stamped_time import StampedTime

RATE, BLOCK, OUT_BLOCK = 16_000, 512, 768
WORD_S, VOICED = 0.11, 0.8
BREATH, FLOOR = 0.15, 1e-4
HEARD_SAMPLES = 200


class Room:
    """The microphone hears what a scenario says; `heard` holds the words the speaker played."""

    def __init__(self, voices):
        self.voices = voices
        self.pending = np.zeros(0, np.float32)
        self.mic = self.speaker = None
        self.heard: list[str] = []
        self.loud = False
        self.blocks = 0
        self.streams = []
        self._run = (0, 0)

    def microphone(self, **options):
        """The input stream factory."""
        self.mic = options["callback"]
        return self._stream("microphone")

    def loudspeaker(self, **options):
        """The output stream factory."""
        self.speaker = options["callback"]
        return self._stream("speaker")

    def _stream(self, name: str):
        stream = SimpleNamespace(name=name, open=True, start=lambda: None, stop=lambda: None)
        stream.close = lambda: setattr(stream, "open", False)
        self.streams.append(stream)
        return stream

    def say(self, text: str):
        """Queues the words as the owner's voice."""
        length = round(WORD_S * RATE)
        voiced = round(length * VOICED)
        for word in text.split():
            sound = np.full(length, BREATH, np.float32)
            sound[:voiced] = self.voices.level(word)
            self.pending = np.concatenate([self.pending, sound])

    def cough(self, seconds: float = 0.2):
        """Queues a sound that carries no word."""
        sound = np.full(round(seconds * RATE), BREATH, np.float32)
        self.pending = np.concatenate([self.pending, sound])

    def pause(self, seconds: float):
        """Queues silence between words."""
        silence = np.full(round(seconds * RATE), FLOOR, np.float32)
        self.pending = np.concatenate([self.pending, silence])

    @property
    def talking(self) -> bool:
        """Whether queued words are still to be heard."""
        return len(self.pending) > 0

    async def run(self):
        """Ticks the clock until cancelled."""
        due = time.time()
        while True:
            due += BLOCK / RATE
            if self.speaker:
                self._play()
            if self.mic:
                block, self.pending = self.pending[:BLOCK], self.pending[BLOCK:]
                block = np.pad(block, (0, BLOCK - len(block)), constant_values=FLOOR)
                self.blocks += 1
                self.mic(block[:, None], BLOCK, StampedTime(due - BLOCK / RATE), None)
            await asyncio.sleep(max(0.0, due - time.time()))

    def _play(self):
        out = np.zeros((OUT_BLOCK, 1), np.float32)
        self.speaker(out, OUT_BLOCK, None, None)
        self.loud = bool(out.any())
        code, count = self._run
        for sample in self.voices.codes(out):
            count = count + 1 if sample == code else 1
            code = sample
            if count == HEARD_SAMPLES and 0 < code <= len(self.voices.words):
                self.heard.append(self.voices.words[code - 1])
        self._run = (code, count)
