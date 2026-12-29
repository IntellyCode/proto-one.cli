"""Every name the rig replaces inside Jarvis, and every internal name it relies on.

A module that moves changes one line here and nothing in a scenario.
"""

import asyncio
import importlib
import pkgutil
import sys
from functools import partial
from unittest.mock import MagicMock

import parakeet_mlx

import jarvis.mac
from jarvis.app import mind_builder, reload_preflight
from jarvis.audio import speech_input
from jarvis.brain.context_assembler import ContextAssembler
from jarvis.bus import EventBus
from jarvis.intentions import intentions
from jarvis.intentions.intention_clock import IntentionClock
from jarvis.lexicon.ordinary_words import VOCABULARY
from jarvis.mac import event_store, osa_runner
from jarvis.memory.turn_log import TurnLog
from jarvis.reflex import Reflex
from jarvis.sdk import claude_gateway, usage_gate
from jarvis.sessions import session_watcher
from jarvis.speech import speech_output, windowed_pass
from jarvis.turns import notices, turn_controller
from tests.rig.ears import Ears
from tests.rig.fake_client import FakeClient
from tests.rig.mouth import Mouth
from tests.rig.vad import Vad

__all__ = ["VOCABULARY", "replace"]

RETRY_S = 1.0
"""The wait before Jarvis tries its own failed turn again."""

TICK_S = 0.2
"""The wait between two looks at the due reminders, and at a spent usage pause."""

TURN_TICK_S = 0.02
"""The beat of the turn loop."""

TRANSCRIPT_LEAD_S = 0.05
"""How long after the VAD stop the utterance is transcribed."""

RESYNC_S = 0.1
"""The wait between two safety reads of the session registry."""

PYOBJC = ("AppKit", "ApplicationServices", "Quartz", "Foundation")

for module in pkgutil.walk_packages(jarvis.mac.__path__, "jarvis.mac."):
    importlib.import_module(module.name)


def replace(
    monkeypatch,
    claude,
    voices,
    mac,
    faults: dict,
    gates: list,
    events: list,
    reflexed: list,
    clock,
):
    """Puts the stand-ins in place of Claude, the speech models, the embedder and the Mac.

    `gates` receives the listening gate of each run, which holds the owner's mute switch, and
    `events` every event Jarvis publishes. `faults["user_write"]` is awaited ahead of each user
    turn's database write, to hold it or to fail it. `reflexed` receives the words of each
    utterance the reflex is asked about, which it answers with no opener, and `clock` is what the
    interpretation's nights run on.
    """
    for_turn, listening = ContextAssembler.for_turn, mind_builder.Listening

    async def held_back(assembler, *args):
        await claude.before_query()
        return await for_turn(assembler, *args)

    def gate(*args, **kwargs):
        gates.append(listening(*args, **kwargs))
        return gates[-1]

    monkeypatch.setattr(ContextAssembler, "for_turn", held_back)
    monkeypatch.setattr(mind_builder, "Listening", gate)

    publish, append = EventBus.publish, TurnLog.append

    def seen(bus, event):
        events.append(event)
        publish(bus, event)

    async def written(log, record):
        if record.speaker == "user" and (fault := faults.get("user_write")):
            await fault()
        await append(log, record)

    monkeypatch.setattr(EventBus, "publish", seen)
    monkeypatch.setattr(TurnLog, "append", written)

    async def run(_runner, *command, timeout_s=None):
        return await mac.run(*command)

    monkeypatch.setattr(
        claude_gateway, "ClaudeSDKClient", lambda options: FakeClient(claude, options)
    )
    monkeypatch.setattr(reload_preflight, "START_CHECK", "pass")
    monkeypatch.setattr(notices, "RETRY_S", RETRY_S)
    monkeypatch.setattr(usage_gate, "POLL_S", TICK_S)
    monkeypatch.setattr(turn_controller, "TICK_S", TURN_TICK_S)
    monkeypatch.setattr(turn_controller, "TRANSCRIPT_LEAD_S", TRANSCRIPT_LEAD_S)
    monkeypatch.setattr(session_watcher, "RESYNC_S", RESYNC_S)
    monkeypatch.setattr(
        intentions,
        "IntentionClock",
        lambda *args, **kwargs: IntentionClock(*args, **{**kwargs, "tick_s": TICK_S}),
    )
    monkeypatch.setattr(speech_input, "VadModel", Vad)
    monkeypatch.setattr(parakeet_mlx, "from_pretrained", lambda path: Ears(voices))
    monkeypatch.setattr(windowed_pass, "get_logmel", lambda audio, config: audio)

    def engine(_config):
        return Mouth(voices, faults.get("speech"))

    monkeypatch.setattr(speech_output, "ENGINES", {"pocket": engine, "qwen": engine})
    monkeypatch.setattr(osa_runner.OsaRunner, "run", run)
    monkeypatch.setattr(event_store, "EventStore", MagicMock())

    async def judged(reflex, text, *args):
        reflexed.append(text)

    monkeypatch.setattr(Reflex, "opener", judged)
    monkeypatch.setattr(
        mind_builder,
        "InterpretationRuns",
        partial(
            mind_builder.InterpretationRuns,
            now=clock.now,
            sleep=lambda _: asyncio.sleep(TURN_TICK_S),
        ),
    )
    for name in PYOBJC:
        monkeypatch.setitem(sys.modules, name, MagicMock())
