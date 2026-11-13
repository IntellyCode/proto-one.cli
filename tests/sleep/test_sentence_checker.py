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
    prompts = PromptLibrary(ROOT / "config" / "prompts", tmp_path, owner())
    return SentenceCheck(gateway, prompts, config.sleep.check_budget_usd)


async def test_options_match_the_verifier_role(checker, gateway, tmp_path, config):
    gateway.script("verifier", reply({"verdicts": [{"index": 0, "supported": True,
                                                    "evidence": "two urns"}]}))
    await checker.check(["Ellsberg used two urns."], "Ellsberg used two urns.", "Rule.", "J-1")
    system_prompt = (tmp_path / "prompts" / "sentence_check.md").absolute()
    assert gateway.opens == [
        {
            "role": "verifier",
            "effort": "low",
            "job_id": "J-1",
            "system_prompt": system_prompt,
            "cwd": (tmp_path / "verifier").absolute(),
            "max_budget_usd": config.sleep.check_budget_usd,
        }
    ]
    assert "Denis's personal assistant" in system_prompt.read_text()
    assert gateway.sessions[0].closed
    assert config.claude.roles["verifier"] == "haiku"


async def test_sentence_checker_asks_with_todays_options(checker, gateway, tmp_path):
    gateway.script("verifier", reply({"verdicts": [{"index": 0, "supported": True,
                                                    "evidence": "Knight"}]}))
    await checker.check(["Knight wrote in 1921."], "Page text.", "Be strict.", "J-2",
                        rule_prompt="personality_verify")
    assert gateway.opens[0] == {
        "role": "verifier",
        "effort": "low",
        "job_id": "J-2",
        "system_prompt": tmp_path / "prompts" / "personality_verify.md",
        "cwd": tmp_path / "verifier",
        "max_budget_usd": 0.5,
    }
    assert gateway.sessions[0].prompts == [
        "[Context]: Rule: Be strict.\n[Context]: Evidence:\nPage text.\n"
        "[Memory]: [0] Knight wrote in 1921."
    ]


async def test_prompt_numbers_items_after_rule_and_context(checker, gateway):
    gateway.script("verifier", reply({"verdicts": [
        {"index": 1, "supported": False, "evidence": "three urns"},
        {"index": 0, "supported": True, "evidence": "Knight"},
    ]}))
    verdicts = await checker.check(
        ["Knight wrote in 1921.", "Ellsberg used two urns."], "Page text.", "Be strict.", "J-1"
    )
    [prompt] = gateway.sessions[0].prompts
    assert prompt == (
        "[Context]: Rule: Be strict.\n[Context]: Evidence:\nPage text.\n"
        "[Memory]: [0] Knight wrote in 1921.\n[Memory]: [1] Ellsberg used two urns."
    )
    assert verdicts == [
        SentenceVerdict(index=0, supported=True, evidence="Knight"),
        SentenceVerdict(index=1, supported=False, evidence="three urns"),
    ]


async def test_the_revision_rule_prompt_takes_items_and_context(checker, gateway, tmp_path):
    gateway.script("verifier", reply({"verdicts": [
        {"index": 0, "supported": True, "evidence": "one assumption"},
    ]}))
    verdicts = await checker.check(
        ["I like one idea.\nCited appraisals:\n[A-1] quote"],
        "## Commitments\n2. I change my mind for evidence.",
        "",
        "J-1",
        rule_prompt="personality_verify",
    )
    [opened] = gateway.opens
    assert opened["system_prompt"] == (tmp_path / "prompts" / "personality_verify.md").absolute()
    assert gateway.sessions[0].prompts == [
        "[Context]: Evidence:\n## Commitments\n2. I change my mind for evidence.\n"
        "[Memory]: [0] I like one idea.\nCited appraisals:\n[A-1] quote"
    ]
    assert verdicts == [SentenceVerdict(index=0, supported=True, evidence="one assumption")]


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


async def test_no_item_makes_no_query(checker, gateway):
    assert await checker.check([], "Evidence.", "Rule.", "J-1") == []
    assert gateway.opens == []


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
