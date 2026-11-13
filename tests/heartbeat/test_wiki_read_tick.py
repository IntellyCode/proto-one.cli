from pathlib import Path

import pytest
from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.contracts import PredictionDraft
from jarvis.heartbeat.wiki_read_tick import QUIET, WikiReadTick
from jarvis.heartbeat.wiki_topics import WikiTopics
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.wiki import WikiReader
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder
from tests.heartbeat.conftest import SECTIONS
from tests.heartbeat.samples import GIST, concerns, prediction, read, reply, tick

PAGE = Path("AmbiguityWiki/wiki/concepts/b.md")
CONFIG = JarvisConfig.load(Path("config/jarvis.yaml"))


def policy_for(run_dir: Path) -> WorkerPolicy:
    workers = CONFIG.workers.model_copy(update={"deny_read": [], "trusted_folders": []})
    paths = CONFIG.paths.model_copy(
        update={"data_dir": run_dir / "data", "config_dir": run_dir / "config"}
    )
    return WorkerPolicy(workers, paths, run_dir)


def build(
    gateway: FakeClaudeGateway,
    config: HeartbeatConfig,
    reader: WikiReader,
    prompts: PromptLibrary,
    wiki: Path,
    concern_list=concerns,
) -> WikiReadTick:
    topics = WikiTopics(wiki, lambda: SECTIONS, FakeEmbedder(), 0.8)
    policy = policy_for(wiki.parent)
    return WikiReadTick(gateway, config, reader, prompts, concern_list, wiki, topics, policy)


async def test_options_match_the_heartbeat_row(heartbeat_config, reader, prompts, wiki):
    gateway = FakeClaudeGateway()
    gateway.script("heartbeat", *tick())
    await build(gateway, heartbeat_config, reader, prompts, wiki).run(PAGE, "H-1")
    [opened] = gateway.opens
    assert opened == {
        "role": "heartbeat",
        "effort": "low",
        "job_id": "H-1",
        "system_prompt": opened["system_prompt"],
        "cwd": wiki,
        "tools": ["Read", "Glob", "Grep"],
        "read_roots": [wiki],
        "deny": policy_for(wiki.parent).deny(),
        "settings": (wiki.parent / "policy" / "read.settings.json").resolve(),
        "loop_guard": True,
        "max_budget_usd": heartbeat_config.max_budget_usd,
    }
    assert opened["system_prompt"].name == "heartbeat_wiki.md"
    assert "{owner}" not in opened["system_prompt"].read_text()
    [session] = gateway.sessions
    assert session.closed


async def test_two_queries_predict_from_the_front_matter_then_read(
    heartbeat_config, reader, prompts, wiki
):
    (wiki / PAGE).write_text('---\ntitle: "b"\ncategory: "Measurement"\n---\n\n# b\n')
    gateway = FakeClaudeGateway()
    gateway.script("heartbeat", *tick(outcome="finding", importance=5, cost=0.03))
    result, cost = await build(gateway, heartbeat_config, reader, prompts, wiki).run(PAGE, "H-1")
    first, second = gateway.sessions[0].prompts
    assert "Title: b" in first and "Category: Measurement" in first
    assert "K-understand" in first
    assert f"# {PAGE}" not in first
    assert str(PAGE) in second and "H-1" in second
    assert result.page.path == str(PAGE)
    assert result.prediction == PredictionDraft(topic="Measurement", text="The page defines risk.")
    assert (result.outcome.outcome, result.outcome.importance) == ("finding", 5)
    assert result.outcome.gist.text == GIST["text"]
    assert (result.outcome.grade.outcome, result.outcome.appraisal) == ("miss", None)
    assert cost == 0.03


@pytest.mark.parametrize("text", ["QUIET", "  QUIET.\n", "```\nQUIET\n```"])
async def test_quiet_sentinel_is_the_quiet_outcome(
    text: str, heartbeat_config, reader, prompts, wiki
):
    gateway = FakeClaudeGateway()
    gateway.script("heartbeat", prediction(), reply(text, cost=0.02))
    result, cost = await build(gateway, heartbeat_config, reader, prompts, wiki).run(PAGE, "H-1")
    assert (result.outcome, cost) == (QUIET, 0.02)


async def test_json_in_prose_and_a_fence_parses(heartbeat_config, reader, prompts, wiki):
    gateway = FakeClaudeGateway()
    [*_, body] = read(outcome="finding", importance=4)
    fenced = f"I read the page. Here is my reply:\n```json\n{body.result}\n```\nDone."
    gateway.script("heartbeat", prediction(), reply(fenced))
    result, _ = await build(gateway, heartbeat_config, reader, prompts, wiki).run(PAGE, "H-1")
    assert result.outcome.importance == 4


@pytest.mark.parametrize(
    "text",
    [
        "Nothing much here.",
        '{"outcome": "finding", "summary": "s", "question": null, "worth_saying": true, '
        '"importance": 8, "instruction": null}',
    ],
)
async def test_unparsed_read_is_a_failed_read_with_its_cost_and_the_raw_reply_logged(
    text: str, heartbeat_config, reader, prompts, wiki
):
    gateway = FakeClaudeGateway()
    gateway.script("heartbeat", prediction(), reply(text, cost=0.07))
    records: list[tuple[str, str]] = []
    sink = logger.add(
        lambda message: records.append(
            (message.record["level"].name, message.record["message"])
        ),
        level="DEBUG",
    )
    try:
        tick_ = build(gateway, heartbeat_config, reader, prompts, wiki)
        result, cost = await tick_.run(PAGE, "H-1")
    finally:
        logger.remove(sink)
    assert (result, cost) == (None, 0.07)
    [session] = gateway.sessions
    assert len(session.prompts) == 2
    assert session.closed
    warning = [message for level, message in records if level == "WARNING"]
    debug = [message for level, message in records if level == "DEBUG"]
    assert any("H-1 read" in message for message in warning)
    assert not any(text[:40] in message for message in warning)
    assert any(text[:40] in message for message in debug)


async def test_unparsed_prediction_ends_the_tick_before_the_read(
    heartbeat_config, reader, prompts, wiki
):
    gateway = FakeClaudeGateway()
    gateway.script("heartbeat", reply("I expect a lot.", cost=0.01), read())
    result, cost = await build(gateway, heartbeat_config, reader, prompts, wiki).run(PAGE, "H-1")
    assert (result, cost) == (None, 0.01)
    assert len(gateway.sessions[0].prompts) == 1


async def test_removed_page_and_failing_concerns_are_failed_reads(
    heartbeat_config, reader, prompts, wiki
):
    gateway = FakeClaudeGateway()
    tick_ = build(gateway, heartbeat_config, reader, prompts, wiki)
    assert await tick_.run(Path("AmbiguityWiki/gone.md"), "H-1") == (None, None)

    async def broken() -> str:
        raise RuntimeError("no concerns")

    failing = build(gateway, heartbeat_config, reader, prompts, wiki, broken)
    assert await failing.run(PAGE, "H-2") == (None, None)
    assert gateway.opens == []
