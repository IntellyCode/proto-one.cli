from pathlib import Path
from typing import Any

import pytest

from jarvis.config import JarvisConfig
from jarvis.turns.end_of_turn_policy import EndOfTurnPolicy
from jarvis.turns.feature_extractor import FeatureExtractor
from jarvis.turns.pause_judge import PauseJudge
from tests.turns.fakes import FakeProsodyMeter, FakeSmartTurn, FakeSpeechInput, tokens
from tests.turns.samples import WORKED_EOT

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")
TURNS = DEFAULTS.turns.model_copy(
    update={"eot": DEFAULTS.turns.eot.model_copy(update=WORKED_EOT)}
)
STOP = 1_000_000.0


class Ticks:
    """Pause recorder holding the ticks of a pause opened at `STOP`."""

    def __init__(self):
        self.started_ts = STOP
        self.ticks: list[dict[str, Any]] = []
        self.tokens: list[Any] = []

    @property
    def n_ticks(self) -> int:
        """The number of ticks recorded."""
        return len(self.ticks)

    def tick(self, entry: dict[str, Any], tokens: list[Any] | None = None):
        """Records `entry` and the token copy."""
        self.tokens = tokens or []
        self.ticks.append(entry)


class Rig:
    """A pause judge on a pause opened at `STOP`."""

    def __init__(self, p: float, text: str, **eot: object):
        config = TURNS.model_copy(update={"eot": TURNS.eot.model_copy(update=eot)})
        self.pause = Ticks()
        self.smart_turn = FakeSmartTurn(p)
        self.meter = FakeProsodyMeter()
        extractor = FeatureExtractor(self.meter)
        policy = EndOfTurnPolicy(config.eot, None)
        self.judge = PauseJudge(
            config, FakeSpeechInput(), self.smart_turn, extractor, policy, self.pause
        )
        self.tokens = tokens(text, STOP)

    async def ticks(self, *silences_s: float, state="user_paused") -> list[str]:
        """Decides one tick per silence in `state`; returns the actions."""
        verdicts = [
            await self.judge.decide(STOP + s, state, self.tokens, STOP - 1.0) for s in silences_s
        ]
        return [v.action for v in verdicts]


async def test_onset_features_once_and_smart_turn_every_fourth_tick():
    rig = Rig(0.5, "so the first thing")
    await rig.ticks(0.2, 0.3, 0.4, 0.5, 0.6)
    assert rig.meter.lengths == [8 * 16_000 - round(0.2 * 16_000)]
    assert rig.smart_turn.calls == 2
    assert rig.pause.n_ticks == 5


async def test_each_tick_records_its_inputs_and_verdict():
    rig = Rig(0.95, "what is the plan for today?")
    assert await rig.ticks(0.2, 0.7) == ["wait", "commit"]
    first, last = rig.pause.ticks
    assert first["silence_ms"] == pytest.approx(200, abs=0.01)
    assert (first["state"], first["p_audio"], first["required_ms"]) == ("user_paused", 0.95, 600)
    assert first["features"]["closing_mark"] == "question"
    assert first["token_count"] == len(rig.tokens)
    assert [t.text for t in rig.pause.tokens][-2:] == [" today", "?"]
    assert (last["action"], last["mode"]) == ("commit", "confident")
    assert rig.judge.p_end == last["p_end"]


async def test_a_hold_in_user_paused_keeps_its_reason_and_time():
    rig = Rig(0.2, "I would like to know the answers")
    assert await rig.ticks(0.2) == ["hold"]
    assert (rig.judge.hold_reason, rig.judge.held_since) == ("low_p_end", STOP + 0.2)
    assert await rig.ticks(0.3, state="user_thinking") == ["hold"]
    assert rig.judge.held_since == STOP + 0.2
    rig.judge.reset()
    assert (rig.judge.p_end, rig.judge.hold_reason, rig.judge.held_since) == (None, None, None)


async def test_view_shows_p_end_while_paused_and_the_hold_while_thinking():
    rig = Rig(0.2, "I would like to know the answers")
    await rig.ticks(0.2)
    paused, thinking, idle = (rig.judge.view(s) for s in ["user_paused", "user_thinking", "idle"])
    assert (paused.p_end, paused.hold_reason, paused.held_since_ts) == (rig.judge.p_end, None, None)
    assert (thinking.hold_reason, thinking.held_since_ts) == ("low_p_end", STOP + 0.2)
    assert (idle.state, idle.p_end, idle.hold_reason) == ("idle", None, None)


async def test_patient_mode_commits_only_at_patient_commit_ms():
    rig = Rig(0.95, "what is the plan for today?", mode="patient")
    assert await rig.ticks(0.2, 0.7, 2.9, 3.05) == ["wait", "wait", "wait", "commit"]
    assert rig.pause.ticks[-1]["mode"] == "late_commit"


async def test_patient_mode_keeps_a_hold():
    rig = Rig(0.2, "I would like to know the answers", mode="patient")
    assert await rig.ticks(0.2, 3.01) == ["hold", "commit"]
    assert rig.pause.ticks[0]["mode"] is None
