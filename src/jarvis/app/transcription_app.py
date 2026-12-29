import asyncio
import sys
from collections.abc import Callable
from functools import partial
from typing import Any

import numpy as np
import sounddevice
from loguru import logger

from jarvis.audio.dictation_mic import DictationMic
from jarvis.audio.transcription import Transcription
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.lexicon import Lexicon
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.machine.machine import Machine
from jarvis.speech.audio_player import SAMPLE_RATE
from jarvis.speech.cues import Cues


class TranscriptionApp:
    """Transcription by itself: the owner's key records, his next press pastes.

    `run` loads the word list and the recogniser, opens the microphone, registers the
    transcription key alone and prints one line once it is ready. It then runs until it is
    cancelled, as Ctrl-C does, or a part stops. Every warning and error of the run prints as one
    line on stderr. The on and off cues play as in Jarvis when `listen.wake_sound` is a file.

    Args:
        config: The settings, with `ui.global_keys.transcribe` bound.
        machine: Holds a recogniser, global keys and a typer; a badge is shown where it has one.
        input_stream: Opens the microphone, shaped like `sounddevice.InputStream`.
        play: Plays one cue of 24 kHz float32 mono samples without blocking.
    """

    def __init__(
        self,
        config: JarvisConfig,
        machine: Machine,
        *,
        input_stream: Callable[..., Any] = sounddevice.InputStream,
        play: Callable[[np.ndarray], None] | None = None,
    ):
        self._config = config
        self._machine = machine
        self._input_stream = input_stream
        self._play = play or partial(
            sounddevice.play, samplerate=SAMPLE_RATE, device=config.tts.output_device
        )

    async def run(self) -> int:
        """Runs until cancelled.

        Returns:
            1, once a part has stopped.
        """
        sink = logger.add(sys.stderr, level="WARNING", format=lambda _: "jarvis: {message}\n")
        try:
            await self._run()
        except Exception as error:
            logger.error("Transcription stopped: {}", error)
            logger.opt(exception=error).debug("Transcription stopped")
        finally:
            logger.remove(sink)
        return 1

    async def _run(self):
        config = self._config
        paths = config.paths
        machine = self._machine
        bus = EventBus(asyncio.get_running_loop())
        lexicon = Lexicon(paths.data_dir, config.lexicon, OrdinaryWords(paths.models_dir))
        await lexicon.start()
        mic = DictationMic(
            machine.recognizer,
            bus,
            lambda words: lexicon.matcher.correct_words(words)[0],
            config.audio.input_device,
            self._input_stream,
        )
        failed = asyncio.Event()
        tasks: list[asyncio.Task[Any]] = []
        keys = None
        try:
            await mic.load()
            mic.open()
            badge = machine.badge
            transcription = Transcription(
                bus,
                lambda: mic,
                machine.typer,
                None if badge is None else badge(paths.data_dir / "badge.json"),
            )
            tasks = [asyncio.create_task(transcription.run(), name="transcription")]
            sound = config.listen.wake_sound
            if sound is not None and sound.is_file():
                cues = Cues(
                    sound,
                    config.listen.off_sound,
                    config.listen.wake_sound_gain_db,
                    bus,
                    self._play,
                    config.listen.transcription_sound,
                )
                tasks.append(asyncio.create_task(cues.run(), name="cues"))
            tasks.append(asyncio.create_task(failed.wait(), name="keys"))
            await asyncio.sleep(0)
            combination = config.ui.global_keys["transcribe"]
            keys = machine.keys(
                bus, {"transcribe": combination}, lambda _: bus.call_soon(failed.set)
            )
            await keys.start()
            print(
                f"jarvis: transcription is ready; press {combination} to record and again to "
                "paste, Ctrl-C to quit",
                flush=True,
            )
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            if keys is not None:
                await keys.close()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await mic.stop()
