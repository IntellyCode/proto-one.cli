"""Every name the rig replaces inside Jarvis, and every internal name it relies on.

A module that moves changes one line here and nothing in a scenario.
"""

import importlib
import pkgutil
import sys
from unittest.mock import MagicMock

import parakeet_mlx

import jarvis.mac
from jarvis.app import core_builder
from jarvis.audio import speech_input
from jarvis.lexicon.ordinary_words import VOCABULARY
from jarvis.mac import event_store, osa_runner
from jarvis.sdk import claude_gateway
from jarvis.speech import speech_output, windowed_pass
from tests.rig.ears import Ears
from tests.rig.fake_client import FakeClient
from tests.rig.mouth import Mouth
from tests.rig.vad import Vad
from tests.rig.vectors import Vectors

__all__ = ["VOCABULARY", "replace"]

PYOBJC = ("AppKit", "ApplicationServices", "Quartz", "Foundation")

for module in pkgutil.walk_packages(jarvis.mac.__path__, "jarvis.mac."):
    importlib.import_module(module.name)


def replace(monkeypatch, claude, voices, mac, faults: dict):
    """Puts the stand-ins in place of Claude, the speech models, the embedder and the Mac."""

    async def run(_runner, *command, timeout_s=None):
        return await mac.run(*command)

    monkeypatch.setattr(
        claude_gateway, "ClaudeSDKClient", lambda options: FakeClient(claude, options)
    )
    monkeypatch.setattr(core_builder, "Embedder", Vectors)
    monkeypatch.setattr(speech_input, "VadModel", Vad)
    monkeypatch.setattr(parakeet_mlx, "from_pretrained", lambda path: Ears(voices))
    monkeypatch.setattr(windowed_pass, "get_logmel", lambda audio, config: audio)

    def engine(_config):
        return Mouth(voices, faults.get("speech"))

    monkeypatch.setattr(speech_output, "ENGINES", {"pocket": engine, "qwen": engine})
    monkeypatch.setattr(osa_runner.OsaRunner, "run", run)
    monkeypatch.setattr(event_store, "EventStore", MagicMock())
    for name in PYOBJC:
        monkeypatch.setitem(sys.modules, name, MagicMock())
