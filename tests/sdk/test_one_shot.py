from pathlib import Path

import pytest
from pydantic import BaseModel

from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.one_shot import OneShot
from jarvis.sdk.run_result import RunResult
from tests.fakes import FakeClaudeGateway

RESULT = RunResult(
    session_id="s-1",
    num_turns=1,
    cost_usd=0.01,
    stop_reason="end_turn",
    is_error=False,
    result=None,
)


class Verdict(BaseModel):
    """A reply that says whether a claim is supported."""

    supported: bool


def shot(gateway: FakeClaudeGateway, tmp_path: Path, rendered: list[Path]) -> OneShot:
    def system_prompt() -> Path:
        rendered.append(tmp_path / "prompts" / "check.md")
        return rendered[-1]

    return OneShot(gateway, "verifier", system_prompt, tmp_path / "verifier", 0.5, "low")


async def test_ask_parses_the_reply_and_closes_the_session(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("verifier", [AssistantText(text='Here: {"supported": true}'), RESULT])
    gateway.script("verifier", [AssistantText(text='{"supported": false}'), RESULT])
    rendered: list[Path] = []
    one_shot = shot(gateway, tmp_path, rendered)
    assert await one_shot.ask("Is it supported?", Verdict, "J-1") == (
        Verdict(supported=True),
        RESULT,
    )
    await one_shot.ask("And now?", Verdict, "J-2")
    assert gateway.opens[0] == {
        "role": "verifier",
        "effort": "low",
        "job_id": "J-1",
        "system_prompt": tmp_path / "prompts" / "check.md",
        "cwd": tmp_path / "verifier",
        "max_budget_usd": 0.5,
    }
    assert gateway.sessions[0].prompts == ["Is it supported?"]
    assert [session.closed for session in gateway.sessions] == [True, True]
    assert len(rendered) == 2


async def test_ask_raises_value_error_for_an_unparsable_reply(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("verifier", [AssistantText(text="No object here."), RESULT])
    with pytest.raises(ValueError):
        await shot(gateway, tmp_path, []).ask("Is it supported?", Verdict, "J-1")
    assert gateway.sessions[0].closed


async def test_text_returns_the_raw_text(tmp_path):
    gateway = FakeClaudeGateway()
    gateway.script("verifier", [AssistantText(text="A plain answer."), RESULT])
    assert await shot(gateway, tmp_path, []).text("Say it.", "J-1") == ("A plain answer.", RESULT)
    assert gateway.sessions[0].prompts == ["Say it."]
