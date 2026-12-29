from collections.abc import Callable
from functools import partial
from typing import Any

from jarvis.app.app_parts import AppParts
from jarvis.audio import SpeechInput
from jarvis.audio.address_classifier import WEIGHTS, AddressClassifier
from jarvis.audio.duplex_audio import DuplexAudio
from jarvis.audio.echo_dump import EchoDump
from jarvis.audio.utterance_dump import UtteranceDump
from jarvis.config import JarvisConfig
from jarvis.contracts import TypedMode
from jarvis.machine.machine import Machine
from jarvis.speech import SpeechOutput
from jarvis.speech.cues import Cues
from jarvis.speech.speech_output import CHARS_PER_S
from jarvis.speech.speech_router import SpeechRouter
from jarvis.speech.text_speech_output import TextSpeechOutput
from jarvis.turns import TurnController
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.ui import TerminalUI
from jarvis.ui.ui_sources import UiSources


class VoiceBuilder:
    """Builds the senses and the voice of a run: speech in and out, the terminal UI, the turns.

    `build` sets the typed-mode flag, Pocket TTS in voice mode, the speech output (the router of
    speech and text in voice mode, the text output in text mode), the terminal UI, and, in voice
    mode, the `Cues` when `listen.wake_sound` is set, and registers the VAD load that sets the
    speech input. `controller` runs the second startup round, then sets the conversation clock and
    the turn controller. The recogniser, the clipboard and the global keys come from
    `machine`. It reads the parts of `CoreBuilder`, `ToolsBuilder` and `MindBuilder`;
    its wiring lambdas read the UI, the turn controller and the speech output at call time.
    In voice mode with both stream factories `None`, `build` creates one `DuplexAudio` on
    `audio.input_device` and `tts.output_device`, with AEC3 set by `audio.echo_cancel`, and hands
    its output side to the speech output and its input side to the speech input, so the audio
    helper runs speaker and microphone and the speech input hears the room with Jarvis's voice
    removed against the exact block the speaker plays; a stopped helper reports the microphone
    failed. Given stream factories reach the speech output and the speech input directly.
    """

    def __init__(
        self,
        config: JarvisConfig,
        voice: bool,
        machine: Machine,
        input_stream: Callable[..., Any] | None,
        output_stream: Callable[..., Any] | None,
    ):
        self._config = config
        self._voice = voice
        self._machine = machine
        self._input_stream = input_stream
        self._output_stream = output_stream

    def build(self, parts: AppParts):
        """Sets the speech output and the terminal UI, and registers the voice-mode loads.

        Args:
            parts: The run's parts, with the parts of the core, tools and mind builders set.
        """
        config = self._config
        paths = config.paths
        input_stream = self._input_stream
        output_stream = self._output_stream
        if self._voice and input_stream is None and output_stream is None:
            audio = config.audio
            dump = (
                EchoDump(paths.data_dir / "echo_dumps", audio.echo_dump_keep)
                if audio.echo_dump
                else None
            )

            def audio_failed(text: str) -> None:
                parts.startup.fail("microphone", text)
                if parts.tts is not None:
                    parts.bus.call_soon(parts.tts.stop)

            duplex = DuplexAudio(
                audio.input_device,
                config.tts.output_device,
                config.tts.blocksize,
                audio.echo_cancel,
                audio.noise_suppression,
                audio_failed,
                dump,
                stream_latency=audio.stream_latency,
            )
            input_stream = duplex.input_stream
            output_stream = duplex.output_stream

        async def mute(muted: bool):
            if parts.listening is not None:
                parts.listening.set_owner_muted(muted)

        parts.typed = TypedMode()
        parts.tts = (
            SpeechOutput(config.tts, config.speech, parts.bus, output_stream)
            if self._voice
            else None
        )
        parts.speech_out = (
            SpeechRouter(
                parts.tts,
                TextSpeechOutput(parts.bus),
                parts.typed,
            )
            if self._voice
            else TextSpeechOutput(parts.bus)
        )
        sound = config.listen.wake_sound
        parts.cues = (
            Cues(
                sound,
                config.listen.off_sound,
                config.listen.wake_sound_gain_db,
                parts.bus,
                lambda samples: parts.tts.play_cue(samples),
                config.listen.transcription_sound,
            )
            if self._voice and sound is not None and sound.is_file()
            else None
        )
        machine = self._machine
        keys = (
            machine.keys(parts.bus, config.ui.global_keys, partial(parts.startup.fail, "hotkeys"))
            if machine.keys is not None and config.ui.global_keys is not None
            else None
        )
        parts.ui = TerminalUI(
            parts.bus,
            config.ui,
            UiSources(
                turn=lambda: parts.controller.view,
                connection_trouble=lambda: parts.brain.responder.connection_trouble,
                playing=lambda: parts.speech_out.is_playing(),
                chars_per_s=CHARS_PER_S[config.tts.engine](config.speech),
                systems=lambda: {**parts.startup.systems, **parts.shutdown.systems},
                agents=parts.agents,
                clipboard=machine.clipboard,
            ),
            paths.data_dir / "logs" / "native.log",
            mute if self._voice else None,
            keys=keys,
        )
        parts.speech_in = None
        if self._voice:

            def load_vad():
                audio = config.audio
                dump = (
                    UtteranceDump(paths.data_dir / "utterance_dumps", audio.utterance_dump_keep)
                    if audio.utterance_dump
                    else None
                )
                parts.speech_in = SpeechInput(
                    config.audio,
                    config.listen,
                    machine.recognizer,
                    parts.bus,
                    parts.lexicon.matcher,
                    parts.lexicon.matcher,
                    parts.speech_out.is_playing,
                    lambda: parts.listening.muted,
                    address_classifier(config, parts),
                    input_stream,
                    dump,
                    lambda: parts.controller.final_carries_stop(),
                )

            parts.startup.register("vad", load_vad)

    async def controller(self, parts: AppParts):
        """Runs the second startup round, then sets the clock and the turn controller.

        Args:
            parts: The run's parts, with the parts of `build` set.
        """
        config = self._config
        memory = parts.memory
        await parts.startup.run()
        parts.clock = ConversationClock(parts.bus, memory.conversations, memory.turns)
        parts.controller = TurnController(
            config.turns,
            config.audio,
            parts.bus,
            parts.speech_in,
            parts.speech_out,
            parts.typed,
            parts.brain.responder,
            parts.notices,
            memory.turns,
            parts.clock,
            muted=lambda: parts.listening is not None and parts.listening.muted,
        )


def address_classifier(config: JarvisConfig, parts: AppParts) -> Callable[[str], bool]:
    """The address classifier's judgement on the run's embedder, from the shipped weights.

    A run without an embedder takes every sentence with the name as addressed.
    """
    if parts.embedder is None:
        return lambda text: True
    return AddressClassifier(parts.embedder, WEIGHTS, config.listen.wake_threshold).addressed
