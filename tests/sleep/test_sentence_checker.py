import pytest

from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sleep.sentence_checker import SentenceChecker
from jarvis.sleep.sentence_verdict import SentenceVerdict
from tests.sleep.conftest import ROOT
from tests.sleep.samples import reply


@pytest.fixture
def checker(gateway, tmp_path, config) -> SentenceChecker:
    prompts = PromptLibrary(ROOT / "config" / "prompts", tmp_path, "Denis")
    return SentenceChecker(gateway, prompts, config.sleep.check_budget_usd)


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
            "max_turns": 1,
            "max_budget_usd": config.sleep.check_budget_usd,
            "stateless": True,
        }
    ]
    assert "Denis's personal assistant" in system_prompt.read_text()
    assert gateway.sessions[0].closed
    assert config.claude.roles["verifier"] == "haiku"


async def test_prompt_numbers_sentences_after_rule_and_evidence(checker, gateway):
    gateway.script("verifier", reply({"verdicts": [
        {"index": 1, "supported": False, "evidence": "three urns"},
        {"index": 0, "supported": True, "evidence": "Knight"},
    ]}))
    verdicts = await checker.check(
        ["Knight wrote in 1921.", "Ellsberg used two urns."], "Page text.", "Be strict.", "J-1"
    )
    [prompt] = gateway.sessions[0].prompts
    assert prompt == (
        "Rule: Be strict.\n\nEvidence:\nPage text.\n\n"
        "Sentences:\n[0] Knight wrote in 1921.\n[1] Ellsberg used two urns."
    )
    assert verdicts == [
        SentenceVerdict(index=0, supported=True, evidence="Knight"),
        SentenceVerdict(index=1, supported=False, evidence="three urns"),
    ]


async def test_sentence_without_a_verdict_is_unsupported(checker, gateway):
    gateway.script("verifier", reply({"verdicts": [
        {"index": 0, "supported": True, "evidence": "a"},
    ]}))
    verdicts = await checker.check(["One.", "Two."], "One.", "Rule.", "J-1")
    assert [verdict.supported for verdict in verdicts] == [True, False]


async def test_no_sentence_makes_no_query(checker, gateway):
    assert await checker.check([], "Evidence.", "Rule.", "J-1") == []
    assert gateway.opens == []


def test_split_keeps_each_sentence_whole():
    text = (
        "Denis asked about risk (Knight, 1921). Jarvis answered at 07:37, e.g. briefly! "
        "Was it enough? \"Yes,\" he said."
    )
    assert SentenceChecker.split(text) == [
        "Denis asked about risk (Knight, 1921).",
        "Jarvis answered at 07:37, e.g. briefly!",
        "Was it enough?",
        "\"Yes,\" he said.",
    ]
    assert SentenceChecker.split("  ") == []
