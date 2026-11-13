import shutil

import pytest

from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.sdk.run_result import RunResult
from jarvis.sdk.text_delta import TextDelta
from tests.brain.conftest import REPO_CONFIG

RESULT = RunResult(
    session_id="s-1", num_turns=1, cost_usd=0.01, stop_reason="end_turn", is_error=False, result=""
)


async def test_summarize_folds_the_lines_into_the_summary_in_one_sonnet_query(
    gateway, prompts, config
):
    prompt = REPO_CONFIG / "prompts" / "handover_summary.md"
    shutil.copy(prompt, config.paths.config_dir / "prompts")
    gateway.script(
        "sleep_agent", [TextDelta(text="Denis compares "), TextDelta(text="models.\n"), RESULT]
    )
    lines = ["Denis: What about maxmin?", "Jarvis: It takes the worst prior."]
    summarizer = ConversationSummarizer(gateway, prompts, config.responder.summary_budget_usd)
    summary = await summarizer.summarize(
        "Denis asked about Ellsberg.", lines, "responder-1"
    )
    assert summary == "Denis compares models."
    [options] = gateway.opens
    assert (options["role"], options["effort"], options["job_id"]) == (
        "sleep_agent",
        "low",
        "responder-1",
    )
    assert options["max_budget_usd"] == config.responder.summary_budget_usd
    assert options["cwd"] == config.paths.data_dir / "run" / "sleep_agent"
    assert "Denis" in options["system_prompt"].read_text()
    assert "{owner}" not in options["system_prompt"].read_text()
    assert gateway.sessions[0].prompts == [
        "Summary so far:\nDenis asked about Ellsberg.\n\n"
        "The conversation that follows it:\nDenis: What about maxmin?\n"
        "Jarvis: It takes the worst prior."
    ]
    assert gateway.sessions[0].closed


@pytest.mark.parametrize(
    "reply",
    [
        [RESULT],
        [TextDelta(text="Partial words"), RESULT.model_copy(update={"is_error": True})],
    ],
)
async def test_an_unusable_summary_raises(gateway, prompts, config, reply):
    prompt = REPO_CONFIG / "prompts" / "handover_summary.md"
    shutil.copy(prompt, config.paths.config_dir / "prompts")
    gateway.script("sleep_agent", reply)
    summarizer = ConversationSummarizer(gateway, prompts, config.responder.summary_budget_usd)
    with pytest.raises(ValueError, match="unusable"):
        await summarizer.summarize(None, ["Denis: Hi."], "responder-1")
    assert gateway.sessions[0].closed


async def test_a_summary_with_a_clean_result_is_kept_whatever_its_text(gateway, prompts, config):
    prompt = REPO_CONFIG / "prompts" / "handover_summary.md"
    shutil.copy(prompt, config.paths.config_dir / "prompts")
    gateway.script("sleep_agent", [TextDelta(text='{"error": "overloaded"}'), RESULT])
    summarizer = ConversationSummarizer(gateway, prompts, config.responder.summary_budget_usd)
    summary = await summarizer.summarize(None, ["Denis: Hi."], "responder-1")
    assert summary == '{"error": "overloaded"}'
    assert gateway.sessions[0].closed
