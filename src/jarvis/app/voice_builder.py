from collections.abc import Callable
from datetime import datetime
from typing import Any

from jarvis.app.app_parts import AppParts
from jarvis.audio import SpeechInput
from jarvis.audio.duplex_audio import DuplexAudio
from jarvis.audio.echo_canceller import EchoCanceller
from jarvis.audio.echo_dump import EchoDump
from jarvis.audio.name_gate import NameGate
from jarvis.config import JarvisConfig
from jarvis.contracts import TypedMode
from jarvis.speech import SpeechOutput
from jarvis.speech.speech_router import SpeechRouter
from jarvis.speech.text_speech_output import TextSpeechOutput
from jarvis.speech.wake_cue import WakeCue
from jarvis.turns import TurnController
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.ui import TerminalUI
from jarvis.ui.ui_sources import UiSources


class VoiceBuilder:
    """Builds the senses and the voice of a run: speech in and out, the terminal UI, the turns.

    `build` sets the typed-mode flag, Pocket TTS in voice mode, the speech output (the router of
    speech and text in voice mode, the text output in text mode), the terminal UI, and, in voice
    mode, the `WakeCue` when `listen.wake_sound` is set, and registers the VAD load that sets the
    speech input. `controller` runs the second startup round, then sets the conversation clock and
    the turn controller. It reads the parts of `CoreBuilder`, `WorkerBuilder` and `MindBuilder`;
    its wiring lambdas read the UI, the turn controller and the speech output at call time.
    With `audio.echo_cancel` on in voice mode, `build` creates one `DuplexAudio` on
    `audio.input_device` and `tts.output_device` and hands its output side to the speech output
    and its input side to the speech input, so speaker and microphone share one stream and the
    speech input hears the room with Jarvis's voice removed against the exact block the speaker
    plays; devices that refuse a shared stream get separate streams aligned by PortAudio's
    timestamps.
    """

    def __init__(
        self,
        config: JarvisConfig,
        voice: bool,
        input_stream: Callable[..., Any],
        output_stream: Callable[..., Any],
    ):
        self._config = config
        self._voice = voice
        self._input_stream = input_stream
        self._output_stream = output_stream

    def build(self, parts: AppParts):
        """Sets the speech output and the terminal UI, and registers the voice-mode loads.

        Args:
            parts: The run's parts, with the parts of the core, worker and mind builders set.
        """
        config = self._config
        paths = config.paths
        input_stream = self._input_stream
        output_stream = self._output_stream
        if self._voice and config.audio.echo_cancel:
            dump = EchoDump(paths.data_dir / "echo_dumps") if config.audio.echo_dump else None
            duplex = DuplexAudio(
                config.audio.input_device,
                config.tts.output_device,
                config.tts.blocksize,
                EchoCanceller(config.audio.noise_suppression),
                dump,
                output_factory=output_stream,
                input_factory=input_stream,
                stream_latency=config.audio.stream_latency,
            )
            input_stream = duplex.input_stream
            output_stream = duplex.output_stream

        async def mute(muted: bool):
            if parts.listening is not None:
                parts.listening.set_owner_muted(muted)

        parts.typed = TypedMode()
        parts.tts = (
            SpeechOutput(config.tts, parts.bus, output_stream)
            if self._voice
            else None
        )
        parts.speech_out = (
            SpeechRouter(
                parts.tts,
                TextSpeechOutput(lambda line: parts.ui.write(line), config.tts, parts.bus),
                parts.typed,
            )
            if self._voice
            else TextSpeechOutput(lambda line: parts.ui.write(line), config.tts, parts.bus)
        )
        sound = config.listen.wake_sound
        parts.wake_cue = (
            WakeCue(
                sound,
                config.listen.wake_sound_gain_db,
                parts.bus,
                lambda samples: parts.tts.play_cue(samples),
            )
            if self._voice and sound is not None
            else None
        )
        parts.ui = TerminalUI(
            parts.bus,
            config.ui,
            UiSources(
                turn=lambda: parts.controller.view,
                human=lambda: parts.vision.latest_state() if parts.vision is not None else None,
                running=parts.pool.running,
                clause=lambda: parts.speech_out.current_clause_text(),
                connection_trouble=lambda: parts.brain.responder.connection_trouble,
                playing=lambda: parts.speech_out.is_playing(),
                systems=lambda: {**parts.startup.systems, **parts.shutdown.systems},
                feed=parts.worker.feed.entries,
                feed_size=config.workers.view_entries,
            ),
            paths.data_dir / "logs" / "native.log",
            mute if self._voice else None,
            lambda task_id, text: parts.pool.steer(task_id, text, parts.owner.label),
            lambda task_id: parts.brain.task_tools.relaunch_for_owner(task_id),
            lambda since: parts.pool.recent(since),
        )
        parts.speech_in = None
        if self._voice:

            def load_vad():
                parts.speech_in = SpeechInput(
                    config.audio,
                    config.listen,
                    paths.models_dir,
                    parts.bus,
                    parts.lexicon.matcher,
                    parts.lexicon.name_matcher,
                    parts.speech_out.is_playing,
                    lambda: parts.listening.muted,
                    input_stream,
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
        parts.clock = ConversationClock(config.turns, parts.bus, memory.conversations, memory.turns)
        parts.controller = TurnController(
            config.turns,
            config.audio,
            config.heartbeat,
            parts.bus,
            parts.speech_in,
            parts.speech_out,
            parts.typed,
            parts.runs,
            parts.vision,
            parts.brain.responder,
            parts.reflector.thoughts,
            parts.riders,
            memory.turns,
            memory.pauses,
            memory.proposals,
            parts.clock,
            lambda now: parts.quiet.contains(datetime.fromtimestamp(now)),
            NameGate(config.listen, parts.lexicon.name_matcher),
            cut_in=config.reflection.cut_in,
            off_record=lambda: parts.off_record.on,
            presented=parts.gate.present,
            unpresented=parts.gate.unpresented,
            ended=parts.gate.ended,
            muted=lambda: parts.listening is not None and parts.listening.muted,
        )
