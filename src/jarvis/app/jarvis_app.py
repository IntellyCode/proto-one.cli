from collections.abc import Callable
from typing import Any, Literal

from jarvis.app.app_lifecycle import RELOAD_CODE as RELOAD_CODE
from jarvis.app.app_lifecycle import AppLifecycle
from jarvis.app.app_parts import AppParts
from jarvis.app.core_builder import CoreBuilder
from jarvis.app.mind_builder import MindBuilder
from jarvis.app.tools_builder import ToolsBuilder
from jarvis.app.voice_builder import VoiceBuilder
from jarvis.config import JarvisConfig
from jarvis.machine.machine import Machine


class JarvisApp:
    """Builds and wires every component, runs the terminal UI and shuts everything down.

    `machine` holds this computer's drivers, and Jarvis runs without what an empty field would
    give; voice mode takes a machine with a recogniser.
    The builders of `app/` construct the parts and `AppLifecycle` runs them.

    `Startup` loads the systems and reports each one, in three rounds whose systems load together.
    The database loads first, with the `OwnerName` from the owner's person row; the gateway, its
    usage gate and every component that renders a prompt are built after it. The lexicon and, in
    voice mode, the VAD model and Smart Turn load next, since the turn controller is built from
    them; the terminal then renders. Then Parakeet and Pocket TTS in voice mode, the memory text
    embedder and the mind's session load together. Once the mind has reported, the turn
    controller starts handling the bus, a typed line sent during loading included, and the
    microphone opens in voice mode.
    Voice mode keeps one `Listening` gate. It closes at the idle deadline, at the M key or at the
    `mute` tool, and the microphone keeps running for the owner's name; a name hit opens the gate
    and the sentence carrying it becomes the first turn.
    Text mode runs the same brain with replies written to the terminal by `TextSpeechOutput`,
    without speech input, and the narrator counts written text as instant. With
    `input_stream` and `output_stream` at `None`, voice mode runs the speaker and the microphone
    in the audio helper; given stream factories serve the speech input and the speech output
    directly.

    The gateway's usage gate is loaded from `kv` with the database, before any component opens a
    session. A background task probes Claude at the gate's schedule.

    Ctrl-R reloads Jarvis. `ReloadWatch` waits for the turn controller to be idle, then
    `ReloadPreflight` checks that the code on disk imports; a failure shows its error as a
    system line and the run goes on. A passing check ends the run with `RELOAD_CODE`: shutdown
    saves a `ReloadState` to `<data_dir>/run/reload.json` in place of ending the conversation.
    The next start takes the file once, and a file that fails to read starts Jarvis as usual:
    the orphan close keeps its conversation, `ConversationClock` resumes it, the mind, the mute
    state and the typed-mode flag return, and the transcript refills from the conversation's
    stored turns.

    The run ends on Ctrl-D or Ctrl-C, or when a background component stops. `Shutdown` runs the
    close step of every system whose load began, the last started first, after cancelling the
    background components: it stops speech in progress, which interrupts the responder, mutes
    the microphone, closes the brain's sessions, ends an open conversation, waits for running
    sends, then stops speech output and speech input and closes the database. The terminal shows
    its closing state throughout and then closes with one final line: that Jarvis stopped,
    whether the conversation is saved, and the log path when a step failed; it closes even when
    the shutdown raises or is cancelled. A failure during startup runs the same shutdown, then
    propagates.
    """

    def __init__(
        self,
        config: JarvisConfig,
        mode: Literal["voice", "text"],
        machine: Machine,
        *,
        input_stream: Callable[..., Any] | None = None,
        output_stream: Callable[..., Any] | None = None,
    ):
        self._config = config
        self._voice = mode == "voice"
        self._machine = machine
        self._input_stream = input_stream
        self._output_stream = output_stream

    async def run(self) -> int:
        """Runs Jarvis until the user quits.

        Returns:
            The process exit code: 0 after the user quits, 1 after a background component
            stopped, `RELOAD_CODE` after a reload.
        """
        config = self._config
        parts = AppParts()
        machine = self._machine
        core = CoreBuilder(config, self._voice, machine)
        lifecycle = AppLifecycle(config, self._voice, parts)
        core.build(parts)
        try:
            await core.open(parts)
            ToolsBuilder(config, machine).build(parts)
            MindBuilder(config, self._voice, machine).build(parts)
            voice = VoiceBuilder(
                config, self._voice, machine, self._input_stream, self._output_stream
            )
            voice.build(parts)
            await voice.controller(parts)
            await lifecycle.start()
            return await lifecycle.wait()
        finally:
            await lifecycle.close()
