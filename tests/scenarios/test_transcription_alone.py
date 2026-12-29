"""`jarvis --transcription`: the key records and pastes, with nothing else of Jarvis running."""

import asyncio
import subprocess
import sys
import textwrap
import time

import numpy as np
import pytest
import soundfile
from loguru import logger

from jarvis import cli
from jarvis.app.transcription_app import TranscriptionApp
from jarvis.audio.streaming_transcriber import PARAKEET_DIR, StreamingTranscriber
from jarvis.machine.machine import Machine
from tests.rig.computer import Badge, Desk, Keys, computer
from tests.rig.room import Room

KEY = "ctrl+cmd+z"
READY = (
    f"jarvis: transcription is ready; press {KEY} to record and again to paste, Ctrl-C to quit\n"
)


class Alone:
    """One run of `TranscriptionApp` over the room, a desk, a badge and the transcription key."""

    def __init__(self, rig, **drivers):
        rig.set(ui={"global_keys": {"interrupt": "option+cmd+grave", "transcribe": KEY}})
        self.config = rig.config
        self.desk, self.keys, self.badge = Desk(), Keys(), Badge()
        fields = {
            "clipboard": self.desk,
            "typer": self.desk,
            "keys": self.keys,
            "badge": self.badge,
        }
        self.machine = computer(rig.config, **fields | drivers)
        self.room = Room(rig.voices)
        self.cues: list[np.ndarray] = []

    async def __aenter__(self):
        app = TranscriptionApp(
            self.config, self.machine, input_stream=self.room.microphone, play=self.cues.append
        )
        self.app = asyncio.create_task(app.run())
        self._card = asyncio.create_task(self.room.run())
        await self.until(lambda: self.keys.started)
        return self

    async def __aexit__(self, *error):
        self.app.cancel()
        await asyncio.gather(self.app, return_exceptions=True)
        self._card.cancel()

    async def until(self, condition, patience: float = 10.0):
        """Waits for `condition()` while the app runs."""
        end = time.monotonic() + patience
        while not condition():
            assert not self.app.done(), f"transcription ended: {self.app.result()}"
            assert time.monotonic() < end, f"waited {patience} s; desk={self.desk.done}"
            await asyncio.sleep(0.01)

    async def silence(self, seconds: float):
        """Waits for the queued words, then `seconds` of silence."""
        await self.until(lambda: not self.room.talking)
        end = self.room.blocks + round(seconds / 0.032)
        await self.until(lambda: self.room.blocks >= end)

    async def dictate(self, *sentences: str) -> list[str]:
        """Presses, says the sentences with pauses between, presses, and returns the pastes."""
        before = len(self.pasted)
        self.keys.press()
        await self.until(lambda: self.badge.states[-1:] == ["recording"])
        for sentence in sentences:
            self.room.say(sentence)
            self.room.pause(0.4)
        await self.silence(0.3)
        self.keys.press()
        await self.until(lambda: len(self.pasted) > before)
        await self.silence(0.3)
        return self.pasted[before:]

    @property
    def pasted(self) -> list[str]:
        """The pasted texts."""
        return [text for kind, text in self.desk.done if kind == "paste"]

    @property
    def stream_open(self) -> bool:
        """Whether the microphone is open."""
        return any(stream.open for stream in self.room.streams)


def word_list(rig):
    folder = rig.config.paths.data_dir
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "lexicon.yaml").write_text("- term: Zonar\n  kind: term\n  aliases: [sonar]\n")


async def test_press_speak_press_pastes_the_corrected_words_once(rig, capsys):
    word_list(rig)
    async with Alone(rig) as j:
        pasted = await j.dictate("remember the blue folder.", "call it sonar today.")

    assert pasted == ["remember the blue folder. call it Zonar today."]
    assert j.badge.states == ["recording", "finishing", "pasted"]
    assert j.badge.closed and j.keys.closed and not j.stream_open
    assert j.keys.bound == {"transcribe": KEY}
    assert capsys.readouterr() == (READY, "")


async def test_words_outside_a_recording_stay_out(rig):
    async with Alone(rig) as j:
        j.room.say("this is private.")
        await j.silence(0.3)
        first = await j.dictate("write this down.")
        j.room.say("so is this.")
        await j.silence(0.3)
        second = await j.dictate("and this.")

    assert [first, second] == [["write this down."], ["and this."]]


async def test_a_long_dictation_arrives_whole_and_in_order(rig):
    folder = rig.config.paths.models_dir / PARAKEET_DIR
    sentences = [
        f"point {number} stands firm and clear."
        for number in ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
    ]
    short_stream = StreamingTranscriber(folder, context=(100, 256))
    async with Alone(rig, recognizer=short_stream) as j:
        pasted = await j.dictate(*sentences)

    assert pasted == [" ".join(sentences)]


async def test_ctrl_c_during_a_recording_ends_cleanly(rig, capsys):
    async with Alone(rig) as j:
        j.keys.press()
        await j.until(lambda: j.badge.states == ["recording"])
        j.room.say("half a thought")
        await j.silence(0.2)

    assert j.app.cancelled()
    assert j.pasted == []
    assert j.badge.closed and j.keys.closed and not j.stream_open
    assert capsys.readouterr().err == ""


async def test_the_cues_sound_at_the_start_and_the_end_of_a_recording(rig, tmp_path):
    sound = tmp_path / "on.wav"
    soundfile.write(sound, np.full(2400, 0.1, np.float32), 24_000)
    rig.set(listen={"wake_sound": sound})
    async with Alone(rig) as j:
        await j.dictate("note this.")

    assert len(j.cues) == 2


async def test_no_cue_sound_set_plays_none(rig):
    async with Alone(rig) as j:
        await j.dictate("note this.")

    assert j.cues == []


async def test_a_session_of_transcription_opens_nothing_else_of_jarvis(rig):
    async with Alone(rig) as j:
        await j.dictate("note this.")

    assert rig.claude.clients == []
    assert not (rig.config.paths.data_dir / "jarvis.db").exists()
    assert rig.voices.words == ["note", "this."]


class FailedKeys(Keys):
    """Keys whose helper fails at the start."""

    async def start(self):
        """Fails as a hot-key helper does."""
        await super().start()
        logger.error("Global keys failed to start: no helper")
        self.on_failed("no helper")


async def test_keys_that_fail_end_it_with_their_line(rig, capsys):
    rig.set(ui={"global_keys": {"transcribe": KEY}})
    keys = FailedKeys()
    machine = computer(rig.config, keys=keys)
    app = TranscriptionApp(rig.config, machine, input_stream=Room(rig.voices).microphone)

    assert await app.run() == 1

    assert capsys.readouterr().err == "jarvis: Global keys failed to start: no helper\n"
    assert keys.closed


async def test_a_microphone_that_does_not_open_ends_it_with_one_line(rig, capsys):
    def microphone(**options):
        raise OSError("no input device")

    machine = computer(rig.config, keys=Keys())
    app = TranscriptionApp(rig.config, machine, input_stream=microphone)

    assert await app.run() == 1

    assert capsys.readouterr().err == "jarvis: Transcription stopped: no input device\n"


class Refused:
    """Permissions without Accessibility."""

    def check(self) -> dict[str, bool]:
        """The one permission, refused."""
        return {"Accessibility": False}


MISSING = {
    "key": "no transcription key is set",
    "recognizer": "no speech recogniser",
    "keys": "no global keys",
    "typer": "no typer",
    "weights": "fetch-models",
    "permissions": "Accessibility is off",
}


@pytest.mark.parametrize("missing", MISSING)
def test_a_missing_piece_ends_it_with_one_line(rig, monkeypatch, tmp_path, capsys, missing):
    weights = tmp_path / "other" / PARAKEET_DIR
    if missing != "weights":
        weights.mkdir(parents=True)
    override = tmp_path / "override.yaml"
    bound = "{}" if missing == "key" else f"{{transcribe: {KEY}}}"
    override.write_text(f"ui:\n  global_keys: {bound}\npaths:\n  models_dir: {tmp_path}/other\n")
    drivers = {"keys": Keys(), "typer": Desk(), "recognizer": StreamingTranscriber(weights)}
    if missing in drivers:
        drivers[missing] = None
    if missing == "permissions":
        drivers["permissions"] = Refused()
    monkeypatch.setattr(cli, "this_machine", lambda config: Machine(**drivers))
    monkeypatch.setattr(cli, "LOCAL", tmp_path / "absent.yaml")
    argv = ["--transcription", "--config", str(override), "--data-dir", str(tmp_path / "data")]

    assert cli.main(argv) == 1

    err = capsys.readouterr().err
    assert MISSING[missing] in err and err.count("\n") == 1, err


INTERRUPTED = """
import os, signal, sys
from pathlib import Path

import numpy as np

from jarvis import cli
from jarvis.contracts import TranscriptionToggleRequested
from jarvis.machine.machine import Machine

root = Path(sys.argv[1])
# A test run started in the background hands its children an ignored Ctrl-C.
signal.signal(signal.SIGINT, signal.default_int_handler)


class Recognizer:
    class weights:
        folder = root

    timed_s = 20.0
    start = stop = begin = feed = abandon = lambda self, *args: None


class Keys:
    def __call__(self, bus, keys, on_failed):
        self.bus = bus
        return self

    async def start(self):
        self.bus.publish(TranscriptionToggleRequested(ts=0.0))
        self.bus._loop.call_later(0.1, os.kill, os.getpid(), signal.SIGINT)

    async def close(self):
        print("keys closed")


class Typer:
    async def paste(self, text):
        print("pasted", text)


class Stream:
    def __init__(self, **options):
        pass

    def start(self):
        pass

    def stop(self):
        print("microphone closed")

    close = lambda self: None


import sounddevice

sounddevice.InputStream = Stream
import jarvis.app.transcription_app as transcription_app

transcription_app.TranscriptionApp.__init__.__kwdefaults__["input_stream"] = Stream
cli.LOCAL = root / "absent.yaml"
cli.this_machine = lambda config: Machine(recognizer=Recognizer(), keys=Keys(), typer=Typer())
code = cli.main(sys.argv[2:])
heavy = ("claude_agent_sdk", "mcp", "sqlite3", "jarvis.sdk", "jarvis.memory", "jarvis.brain",
         "jarvis.speech.speech_output", "jarvis.speech.pocket_tts_engine", "pocket_tts", "torch")
loaded = [name for name in sys.modules if name.startswith(heavy)]
allowed = {"jarvis.memory", "jarvis.memory.embedder", "jarvis.memory.text_embedder",
           "jarvis.speech.pocket_tts_engine"}
print("loaded", sorted(set(loaded) - allowed))
raise SystemExit(code)
"""


def test_ctrl_c_ends_the_program_and_it_has_loaded_no_claude_database_or_voice(tmp_path):
    override = tmp_path / "override.yaml"
    override.write_text(
        f"ui:\n  global_keys: {{transcribe: {KEY}}}\npaths:\n  models_dir: {tmp_path}/models\n"
    )
    argv = ["--transcription", "--config", str(override), "--data-dir", str(tmp_path / "data")]

    done = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(INTERRUPTED), str(tmp_path), *argv],
        capture_output=True,
        text=True,
        timeout=25,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[1:] == ["keys closed", "microphone closed", "loaded []"]
    assert done.stderr == ""


async def test_a_microphone_gone_silent_is_opened_again_at_the_key(rig):
    async with Alone(rig) as run:
        await run.silence(0.1)
        run.room.mic = None
        await asyncio.sleep(1.1)
        assert await run.dictate("hello again") == ["hello again"]
        assert [stream.open for stream in run.room.streams] == [False, True]
