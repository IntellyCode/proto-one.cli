import asyncio
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from loguru import logger

from jarvis.app.app_parts import AppParts
from jarvis.audio import SpeechInput
from jarvis.audio.name_gate import NameGate
from jarvis.config import JarvisConfig
from jarvis.contracts import SystemStatus, SystemStatusChanged, TypedMode
from jarvis.people.owner_voice import OwnerVoice
from jarvis.speech import SpeechOutput
from jarvis.speech.speech_router import SpeechRouter
from jarvis.speech.text_speech_output import TextSpeechOutput
from jarvis.turns import TurnController
from jarvis.turns.conversation_clock import ConversationClock
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.feature_extractor import FeatureExtractor
from jarvis.turns.pause_audio_store import PauseAudioStore
from jarvis.turns.prosody_meter import ProsodyMeter
from jarvis.turns.smart_turn_model import MODEL_FILE, SmartTurnModel
from jarvis.turns.turn_calibration import TurnCalibration
from jarvis.ui import TerminalUI
from jarvis.ui.ui_sources import UiSources

SILENT_MICROPHONE = "microphone silent; restart Jarvis"


class VoiceBuilder:
    """Builds the senses and the voice of a run: speech in and out, the terminal UI, the turns.

    `build` sets the typed-mode flag, Pocket TTS in voice mode, the speech output (the router of
    speech and text in voice mode, the text output in text mode), the terminal UI, and, in voice
    mode, registers the VAD and Smart Turn loads that set the speech input and the Smart Turn
    model. `controller` runs the second startup round, then sets the conversation clock, the
    calibration path and the turn controller. It reads the parts of `CoreBuilder`,
    `WorkerBuilder` and `MindBuilder`; its wiring lambdas read the UI, the turn controller and
    the speech output at call time. With `audio.echo_cancel` on and the default input and output
    devices, `build` starts a `VoiceProcessingEngine` and passes its streams to the speech input
    and output; a configured device or a failed start logs one line and clears `echo_cancel`. The
    engine's silent-microphone report publishes the `microphone` system as failed with the detail
    `SILENT_MICROPHONE`.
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
            if config.audio.input_device is None and config.tts.output_device is None:
                from jarvis.audio.voice_processing_engine import VoiceProcessingEngine

                engine = VoiceProcessingEngine(
                    config.audio.ducking,
                    config.audio.advanced_ducking,
                    config.audio.agc,
                    config.audio.tap_timeout_s,
                    lambda: self._microphone_silent(parts),
                )
                try:
                    engine.start()
                except Exception as error:
                    logger.warning("Voice processing failed to start: {}", error)
                    config.audio = config.audio.model_copy(update={"echo_cancel": False})
                else:
                    input_stream = engine.input_stream
                    output_stream = engine.output_stream
            else:
                logger.info(
                    "Echo cancellation needs the default input and output devices; "
                    "a chosen device leaves it off"
                )
                config.audio = config.audio.model_copy(update={"echo_cancel": False})

        async def mute(muted: bool):
            if parts.listening is not None:
                parts.listening.set_owner_muted(muted)

        parts.typed = TypedMode()
        parts.tts = SpeechOutput(config.tts, parts.bus, output_stream) if self._voice else None
        parts.speech_out = (
            SpeechRouter(
                parts.tts,
                TextSpeechOutput(lambda line: parts.ui.write(line), config.tts, parts.bus),
                parts.typed,
            )
            if self._voice
            else TextSpeechOutput(lambda line: parts.ui.write(line), config.tts, parts.bus)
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
        )
        parts.speech_in = parts.smart_turn = None
        if self._voice:

            def load_vad():
                owner_voice = (
                    None
                    if parts.speaker_embedder is None
                    else OwnerVoice(parts.speaker_embedder, parts.people.gallery)
                )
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
                    None if owner_voice is None else owner_voice.match,
                )

            async def load_smart_turn():
                parts.smart_turn = await asyncio.to_thread(
                    SmartTurnModel,
                    paths.models_dir / MODEL_FILE,
                    config.turns.smart_turn_threads,
                )

            parts.startup.register("vad", load_vad)
            parts.startup.register("smart_turn", load_smart_turn)

    def _microphone_silent(self, parts: AppParts):
        status = SystemStatus(
            system="microphone",
            status="failed",
            detail=SILENT_MICROPHONE,
            took_s=None,
        )
        parts.bus.publish_threadsafe(SystemStatusChanged(ts=time.time(), status=status))

    async def controller(self, parts: AppParts):
        """Runs the second startup round, then sets the clock and the turn controller.

        Args:
            parts: The run's parts, with the parts of `build` set.
        """
        config = self._config
        paths = config.paths
        memory = parts.memory
        await parts.startup.run()
        parts.clock = ConversationClock(config.turns, parts.bus, memory.conversations, memory.turns)
        parts.calibration = paths.data_dir / "turn_calibration.json"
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
            memory.turns,
            memory.pauses,
            memory.proposals,
            parts.clock,
            parts.smart_turn,
            FeatureExtractor(ProsodyMeter()),
            EndOfTurnPolicy(config.turns.eot, TurnCalibration.load(parts.calibration)),
            PauseAudioStore(paths.data_dir / "pause_audio", config.turns.eot.pause_audio_cap),
            lambda now: parts.quiet.contains(datetime.fromtimestamp(now)),
            NameGate(config.listen, parts.lexicon.name_matcher),
            cut_in=config.reflection.cut_in,
            off_record=lambda: parts.off_record.on,
            presented=parts.gate.present,
            unpresented=parts.gate.unpresented,
            ended=parts.gate.ended,
            muted=lambda: parts.listening is not None and parts.listening.muted,
        )
