import pytest

from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.run_result import RunResult
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.sleep.sentence_verdict import SentenceVerdict
from tests.fakes.fake_sdk_session import Fail
from tests.fakes.owner import owner
from tests.sleep.conftest import ROOT
from tests.sleep.samples import reply


@pytest.fixture
def checker(gateway, tmp_path, config) -> SentenceCheck:
    prompts = PromptLibrary(ROOT / "config" / "prompts", tmp_path, owner(), "Jarvis")
    return SentenceCheck(gateway, prompts, config.sleep.check_budget_usd)


async def test_every_item_supported_keeps_every_verdict(checker, gateway):
    gateway.script("verifier", reply({"verdicts": [
        {"index": 0, "supported": True, "evidence": "a"},
        {"index": 1, "supported": True, "evidence": "b"},
    ]}))
    verdicts = await checker.check(["One.", "Two."], "One. Two.", "Rule.", "J-1")
    assert verdicts == [
        SentenceVerdict(index=0, supported=True, evidence="a"),
        SentenceVerdict(index=1, supported=True, evidence="b"),
    ]


async def test_sentence_without_a_verdict_is_unsupported(checker, gateway):
    gateway.script("verifier", reply({"verdicts": [
        {"index": 0, "supported": True, "evidence": "a"},
    ]}))
    verdicts = await checker.check(["One.", "Two."], "One.", "Rule.", "J-1")
    assert [verdict.supported for verdict in verdicts] == [True, False]


async def test_malformed_json_raises_and_closes_the_session(checker, gateway):
    gateway.script("verifier", [
        AssistantText(text="No verdict here."),
        RunResult(
            session_id="s-1",
            num_turns=1,
            cost_usd=0.01,
            stop_reason="end_turn",
            is_error=False,
            result=None,
        ),
    ])
    with pytest.raises(ValueError):
        await checker.check(["One."], "Evidence.", "Rule.", "J-1")
    assert gateway.sessions[0].closed


async def test_a_failing_verifier_raises_and_closes_the_session(checker, gateway):
    gateway.script("verifier", [Fail(RuntimeError("connection dropped"))])
    with pytest.raises(RuntimeError):
        await checker.check(["One."], "Evidence.", "Rule.", "J-1")
    assert gateway.sessions[0].closed


def test_split_keeps_each_sentence_whole():
    text = (
        "Denis asked about risk (Knight, 1921). Jarvis answered at 07:37, e.g. briefly! "
        "Was it enough? \"Yes,\" he said."
    )
    assert SentenceCheck.split(text) == [
        "Denis asked about risk (Knight, 1921).",
        "Jarvis answered at 07:37, e.g. briefly!",
        "Was it enough?",
        "\"Yes,\" he said.",
    ]
    assert SentenceCheck.split("  ") == []
