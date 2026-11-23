from collections.abc import Callable
from typing import Any, Literal

from jarvis.app.app_lifecycle import RELOAD_CODE as RELOAD_CODE
from jarvis.app.app_lifecycle import AppLifecycle
from jarvis.app.app_parts import AppParts
from jarvis.app.core_builder import CoreBuilder
from jarvis.app.maintenance_builder import MaintenanceBuilder
from jarvis.app.mind_builder import MindBuilder
from jarvis.app.voice_builder import VoiceBuilder
from jarvis.app.worker_builder import WorkerBuilder
from jarvis.config import JarvisConfig


class JarvisApp:
    """Builds and wires every component, runs the terminal UI and shuts everything down.

    The builders of `app/` construct the parts and `AppLifecycle` runs them.

    `Startup` loads the systems and reports each one, in three rounds whose systems load together.
    The database and the CAM++ speaker embedder, on a worker thread, load first; with the model
    file absent the embedder reports `failed` with that detail and `People` labels every segment
    as the owner with band `assumed`. The database step loads the `OwnerName` from the owner's
    person row and ranks the core memories with `CorePass`; the gateway, its usage gate and every
    component that renders a prompt are built after it. The lexicon, the stored voice profiles of
    `People` and, in voice mode, the VAD model and Smart Turn load next, since the turn
    controller is built from them; the controller's subscription and the speaker labelling of
    `People` then open and the terminal renders. One `SpeakerRuns` reads the speakers of each
    turn for the turn controller and the mind, and every roster change reloads the lexicon's
    matcher with the aliases of the people present. Then Parakeet and Pocket TTS in voice mode,
    the memory text embedder, the camera when vision runs, the mind's session and the
    reflection's listening on the bus load together; the `Reflector` closes after the end of the
    conversation, so its queue expires the conversation's thoughts. Once the mind has reported,
    the turn controller starts handling the bus, a typed line sent during loading included, the
    microphone opens in voice mode, and the heartbeat starts.
    Voice mode keeps one `Listening` gate. It closes at the idle deadline, at the M key or at the
    `mute` tool, and the microphone keeps running for the owner's name; a name hit opens the gate
    and the sentence carrying it becomes the first turn.
    Text mode runs the same brain with replies written to the terminal by `TextSpeechOutput`,
    without speech input or camera, and the narrator counts written text as instant. `vision=True`
    adds the camera in voice mode
    when `vision.enabled` holds too; the command line leaves it out in the current stage.
    `heartbeat=False` leaves the heartbeat out. With `input_stream` and `output_stream` at `None`,
    voice mode runs the speaker and the microphone in the audio helper; given stream factories
    serve the speech input and the speech output directly.

    `MaintenanceRunner` schedules every maintenance pass. The end tier runs the sleep ingest and
    the lessons capture over the conversations awaiting each, then the character appraisal over
    the conversations of this run whose ingest and capture both finished. The long and daily tiers
    run that same end drain first, so a conversation whose pass failed is retried at the next
    tick. The daily tier also runs the `IdentityPass` over the speaker corrections, and, last,
    `CorePass`. The weekly character pass
    waits for the background seed.

    The gateway's usage gate is loaded from `kv` with the database, before any component opens a
    session. A background task probes Claude at the gate's schedule, and the maintenance runner
    holds every tier while usage is spent.

    Ctrl-R reloads Jarvis. `ReloadWatch` waits for the turn controller to be idle, then
    `ReloadPreflight` checks that the code on disk imports; a failure shows its error as a
    system line and the run goes on. A passing check ends the run with `RELOAD_CODE`: shutdown
    saves a `ReloadState` to `<data_dir>/run/reload.json` in place of ending the conversation
    and its maintenance passes, the requests of every queued and running task included, which
    are saved without the worker grace wait. The next start takes the file once, and a file that
    fails to read starts Jarvis as usual: the orphan close keeps its conversation,
    `ConversationClock` resumes it, the mind, the reflection with its queued thoughts, the
    people, the mute state, the typed-mode flag and the core numbers return, the saved tasks are
    submitted again and the transcript refills from the conversation's stored turns.

    The run ends on Ctrl-D or Ctrl-C, or when a background component stops. `Shutdown` runs the
    close step of every system whose load began, the last started first, after cancelling the
    background components and the seed: it stops speech in progress, which interrupts the
    responder, mutes the microphone, gives running workers `WORKER_GRACE_S` to finish and cancels
    the rest, closes the brain's sessions, ends an open conversation and drains the end tier for
    up to `MAINTENANCE_TIMEOUT_S`, then stops the camera, speech output and speech input and
    closes the database. The terminal shows its closing state throughout and then closes with one
    final line: that Jarvis stopped, whether the conversation is saved, and the log path when a
    step failed; it closes even when the shutdown raises or is cancelled. A failure during startup
    runs the same shutdown, then propagates.
    """

    def __init__(
        self,
        config: JarvisConfig,
        mode: Literal["voice", "text"],
        heartbeat: bool,
        *,
        vision: bool = False,
        input_stream: Callable[..., Any] | None = None,
        output_stream: Callable[..., Any] | None = None,
    ):
        self._input_stream = input_stream
        self._output_stream = output_stream
        voice = mode == "voice"
        self._config = config.model_copy(
            update={
                "vision": config.vision.model_copy(
                    update={"enabled": voice and vision and config.vision.enabled}
                ),
                "heartbeat": config.heartbeat.model_copy(
                    update={"enabled": heartbeat and config.heartbeat.enabled}
                ),
            }
        )
        self._voice = voice

    async def run(self) -> int:
        """Runs Jarvis until the user quits.

        Returns:
            The process exit code: 0 after the user quits, 1 after a background component
            stopped, `RELOAD_CODE` after a reload.
        """
        config = self._config
        parts = AppParts()
        core, lifecycle = CoreBuilder(config, self._voice), AppLifecycle(config, self._voice, parts)
        core.build(parts)
        try:
            await core.open(parts)
            WorkerBuilder(config).build(parts)
            MindBuilder(config, self._voice).build(parts)
            voice = VoiceBuilder(config, self._voice, self._input_stream, self._output_stream)
            voice.build(parts)
            await voice.controller(parts)
            MaintenanceBuilder(config).build(parts)
            await lifecycle.start()
            return await lifecycle.wait()
        finally:
            await lifecycle.close()
