"""Jarvis on a computer that offers less, and the drivers it does offer, in use."""

import asyncio
import io
from pathlib import Path

from jarvis import cli
from jarvis.app.initializer import Initializer
from jarvis.contracts import TranscriptionChanged, TranscriptionToggleRequested
from jarvis.machine.machine import Machine
from jarvis.skills.skills import BUNDLED_PLUGIN
from tests.rig.computer import Desk, computer
from tests.rig.steps import say, use


class Keys:
    """Plays the global keys: `press` publishes what a key press publishes."""

    def __init__(self):
        self.bus = None

    def __call__(self, bus, keys, on_failed):
        """The keys factory."""
        self.bus = bus
        return self

    async def start(self):
        """Registers nothing."""

    async def close(self):
        """Releases nothing."""

    def press(self):
        """The transcribe key."""
        self.bus.publish(TranscriptionToggleRequested(ts=0.0))


class Badge:
    """Plays the badge and keeps the states it showed."""

    def __init__(self):
        self.states: list[str] = []
        self.closed = False

    def __call__(self, position_file: Path):
        """The badge factory."""
        return self

    async def start(self):
        """Shows nothing yet."""

    def state(self, name: str):
        """Keeps the state."""
        self.states.append(name)

    def level(self, rms: float):
        """Draws nothing."""

    async def close(self):
        """Records the close."""
        self.closed = True


def pasted(desk: Desk) -> list[str]:
    return [text for kind, text in desk.done if kind == "paste"]


async def dictate(rig, **drivers) -> Desk:
    """Presses the key, speaks, presses again, and returns the desk the text reached."""
    desk, keys = Desk(), Keys()
    rig.set(ui={"global_keys": {"transcribe": "ctrl+cmd+z"}})
    rig.machine = computer(rig.config, clipboard=desk, typer=desk, keys=keys, **drivers)

    def changes():
        return [e.on for e in rig.events if isinstance(e, TranscriptionChanged)]

    async with rig.run() as j:
        keys.press()
        await j.until(lambda: changes() == [True])
        j.say("remember the blue folder")
        await j.silence(0.5)
        keys.press()
        await j.until(lambda: pasted(desk))
    assert rig.claude.asked() == []
    return desk


async def test_an_empty_machine_answers_a_typed_line(rig):
    rig.machine = Machine()
    rig.set(reflex={"enabled": True}, ui={"global_keys": {"transcribe": "ctrl+cmd+z"}})
    rig.claude.mind = lambda query: [say("Hello Alex.")]

    async with rig.run("text") as j:
        j.type("hello Jarvis")
        await j.until(lambda: "Hello Alex." in j.screen)

    assert j.code == 0


async def test_a_press_speak_press_pastes_once_and_shows_the_badge(rig):
    badge = Badge()
    desk = await dictate(rig, badge=badge)

    assert pasted(desk) == ["remember the blue folder"]
    assert badge.states == ["recording", "finishing", "pasted"]
    assert badge.closed


async def test_transcription_works_without_a_badge(rig):
    desk = await dictate(rig)

    assert pasted(desk) == ["remember the blue folder"]


async def test_the_screen_tools_type_through_the_typer_of_the_machine(rig):
    desk = Desk()
    rig.set(automation={"screen": True}, claude={"permissions": "auto"})
    rig.machine = computer(rig.config, typer=desk)
    rig.claude.mind = lambda query: [use("type_text", text="Dear Maya"), say("Done.")]

    async with rig.run("text") as j:
        j.type("type it")
        await j.until(lambda: "Done." in j.screen)

    assert desk.done == [("type", "Dear Maya")]


def test_a_voice_run_without_a_recogniser_ends_with_one_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "this_machine", lambda config: Machine())
    monkeypatch.setattr(cli, "LOCAL", tmp_path / "absent.yaml")

    assert cli.main(["--data-dir", str(tmp_path / "data")]) == 1

    assert capsys.readouterr().err == (
        "jarvis: this computer has no speech recogniser; start Jarvis with `--text`\n"
    )


def test_init_finishes_on_an_empty_machine(rig, tmp_path):
    initializer = Initializer(rig.config, tmp_path / "CLAUDE.md", BUNDLED_PLUGIN, Machine())
    output = io.StringIO()

    output.write("\n".join(asyncio.run(initializer.run())))

    assert "Init finished." in output.getvalue()
    assert "permission" not in output.getvalue()
