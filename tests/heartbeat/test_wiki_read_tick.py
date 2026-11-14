import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from loguru import logger

from jarvis.config import JarvisConfig
from jarvis.config.access_config import AccessConfig
from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.contracts import FileEntry, FoundFiles, PredictionDraft
from jarvis.heartbeat.read_start import ReadStart
from jarvis.heartbeat.steer import Steer
from jarvis.heartbeat.wiki_read_tick import QUIET, WikiReadTick
from jarvis.heartbeat.wiki_topics import WikiTopics
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk.sdk_message import SdkMessage
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.wiki import WikiReader
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder
from tests.heartbeat.conftest import SECTIONS
from tests.heartbeat.samples import GIST, concerns, prediction, read, reply

PAGE = Path("AmbiguityWiki/wiki/concepts/b.md")
CONFIG = JarvisConfig.load(Path("config/jarvis.yaml"))
STEER = Steer(
    intention_id="I-1",
    subject="urn models",
    created_ts=0.0,
    weight=0.8,
    reads=[],
    total_reads=0,
    on_idea_reads=0,
)


def policy_for(run_dir: Path) -> WorkerPolicy:
    access = AccessConfig(deny_read=[])
    workers = CONFIG.workers.model_copy(update={"trusted_folders": []})
    paths = CONFIG.paths.model_copy(
        update={"data_dir": run_dir / "data", "config_dir": run_dir / "config"}
    )
    return WorkerPolicy(access, workers, paths, run_dir)


class FakeSearch:
    """Stand-in for `FileSearch` with scripted `recent` and `listing` and a scripted `holds`."""

    def __init__(
        self,
        recent: FoundFiles | None = None,
        listing: FoundFiles | None = None,
        holds: bool = True,
    ) -> None:
        empty = FoundFiles(entries=[], total=0, status="complete")
        self.recent_result = empty if recent is None else recent
        self.listing_result = empty if listing is None else listing
        self.hold = holds
        self.held: list[Path] = []

    async def recent(
        self, folder: Path | None = None, inside: list[Path] | None = None
    ) -> FoundFiles:
        """Returns the scripted recent files."""
        return self.recent_result

    async def listing(self, folder: Path, inside: list[Path] | None = None) -> FoundFiles:
        """Returns the scripted folder listing."""
        return self.listing_result

    async def holds(self, path: Path, inside: list[Path] | None = None) -> bool:
        """Records `path` and returns the scripted answer."""
        self.held.append(path)
        return self.hold


class Memories:
    """Stand-in for `MemoryRepository` with scripted due gists."""

    def __init__(self, due: list[dict] | None = None) -> None:
        self._due = [SimpleNamespace(attrs=attrs) for attrs in due or []]

    async def gists_due(self, now: float) -> list[SimpleNamespace]:
        """Returns the scripted due gists."""
        return self._due


def entry(
    path: Path, kind: str = "file", modified: float = 0.0, opened: float | None = None
) -> FileEntry:
    return FileEntry(
        path=str(path),
        kind=kind,
        size=None if kind == "folder" else 1,
        modified=modified,
        opened=opened,
    )


def choice(path: Path, cost: float = 0.01) -> list[SdkMessage]:
    return reply(json.dumps({"path": str(path)}), cost=cost)


def build(
    gateway: FakeClaudeGateway,
    config: HeartbeatConfig,
    reader: WikiReader,
    prompts: PromptLibrary,
    wiki: Path,
    concern_list=concerns,
    search: FakeSearch | None = None,
    memories: Memories | None = None,
) -> WikiReadTick:
    topics = WikiTopics(wiki, lambda: SECTIONS, FakeEmbedder(), 0.8)
    policy = policy_for(wiki.parent)
    return WikiReadTick(
        gateway,
        config,
        reader,
        prompts,
        concern_list,
        wiki,
        topics,
        policy,
        search if search is not None else FakeSearch(),
        memories if memories is not None else Memories(),
    )


async def test_the_session_carries_the_browse_tools_and_the_turn_cap(
    heartbeat_config, reader, prompts, wiki
):
    gateway = FakeClaudeGateway()
    gateway.script("heartbeat", choice(wiki / PAGE), prediction(), read())
    await build(gateway, heartbeat_config, reader, prompts, wiki).run(
        ReadStart(page=None, steer=None), "H-1"
    )
    [opened] = gateway.opens
    assert opened["role"] == "heartbeat"
    assert opened["effort"] == "low"
    assert opened["job_id"] == "H-1"
    assert opened["cwd"] == wiki
    assert opened["tools"] == ["Read", "Glob", "Grep"]
    assert opened["read_roots"] == [wiki]
    assert opened["mcp_tools"] == ["find_files", "list_folder"]
    assert opened["max_turns"] == heartbeat_config.max_turns
    assert opened["deny"] == policy_for(wiki.parent).deny()
    assert opened["settings"] == (wiki.parent / "policy" / "read.settings.json").resolve()
    assert opened["loop_guard"] is True
    assert opened["max_budget_usd"] == heartbeat_config.max_budget_usd
    assert opened["worker_mcp"]["name"] == "jarvis"
    assert opened["system_prompt"].name == "heartbeat_wiki.md"
    assert "{owner}" not in opened["system_prompt"].read_text()
    [session] = gateway.sessions
    assert session.closed


async def test_three_queries_choose_predict_and_read(
    heartbeat_config, reader, prompts, wiki
):
    (wiki / PAGE).write_text('---\ntitle: "b"\ncategory: "Measurement"\n---\n\n# b\n')
    recent = FoundFiles(
        entries=[entry(wiki / "notes.md", modified=1.0, opened=2.0)],
        total=1,
        status="complete",
    )
    listing = FoundFiles(
        entries=[entry(wiki / "AmbiguityWiki", kind="folder", modified=3.0)],
        total=1,
        status="complete",
    )
    gateway = FakeClaudeGateway()
    gateway.script(
        "heartbeat",
        choice(wiki / PAGE),
        prediction(),
        read(outcome="finding", importance=5, cost=0.03),
    )
    result, cost = await build(
        gateway,
        heartbeat_config,
        reader,
        prompts,
        wiki,
        search=FakeSearch(recent=recent, listing=listing),
    ).run(ReadStart(page=None, steer=None), "H-1")
    first, second, third = gateway.sessions[0].prompts
    assert "Opened lately" in first and "The folder" in first and "My concerns" in first
    assert str(wiki / "notes.md") in first and "opened" in first
    assert f"{wiki / 'AmbiguityWiki'}/" in first
    assert "Title: b" in second and "Category: Measurement" in second
    assert "K-understand" in second
    assert f"# {PAGE}" not in second
    assert str(PAGE) in third and "H-1" in third
    assert result.page.path == str(PAGE)
    assert result.prediction == PredictionDraft(topic="Measurement", text="The page defines risk.")
    assert (result.outcome.outcome, result.outcome.importance) == ("finding", 5)
    assert result.outcome.gist.text == GIST["text"]
    assert (result.outcome.grade.outcome, result.outcome.appraisal) == ("miss", None)
    assert cost == 0.03


async def test_due_pages_reach_the_first_query(heartbeat_config, reader, prompts, wiki):
    due_page = "AmbiguityWiki/wiki/sources/c.md"
    gateway = FakeClaudeGateway()
    gateway.script("heartbeat", choice(wiki / PAGE), prediction(), read())
    await build(
        gateway,
        heartbeat_config,
        reader,
        prompts,
        wiki,
        memories=Memories(due=[{"page": due_page}]),
    ).run(ReadStart(page=None, steer=None), "H-1")
    first = gateway.sessions[0].prompts[0]
    assert "due for a fresh look" in first
    assert str(wiki / due_page) in first


async def test_a_steered_read_names_the_interest_and_its_starting_file(
    heartbeat_config, reader, prompts, wiki
):
    gateway = FakeClaudeGateway()
    gateway.script("heartbeat", choice(wiki / PAGE), prediction(), read())
    await build(gateway, heartbeat_config, reader, prompts, wiki).run(
        ReadStart(page=PAGE, steer=STEER), "H-1"
    )
    first, _, third = gateway.sessions[0].prompts
    assert "the owner's interest in: urn models" in first
    assert str(wiki / PAGE) in first
    assert "on_subject" in third


async def test_an_undirected_read_names_no_interest(heartbeat_config, reader, prompts, wiki):
    gateway = FakeClaudeGateway()
    gateway.script("heartbeat", choice(wiki / PAGE), prediction(), read())
    await build(gateway, heartbeat_config, reader, prompts, wiki).run(
        ReadStart(page=None, steer=None), "H-1"
    )
    assert all("on_subject" not in prompt for prompt in gateway.sessions[0].prompts)


async def test_a_choice_outside_the_readable_files_is_a_failed_read(
    heartbeat_config, reader, prompts, wiki
):
    search = FakeSearch(holds=False)
    gateway = FakeClaudeGateway()
    gateway.script("heartbeat", choice(wiki / PAGE, cost=0.04), prediction(), read())
    result, cost = await build(
        gateway, heartbeat_config, reader, prompts, wiki, search=search
    ).run(ReadStart(page=None, steer=None), "H-1")
    assert (result, cost) == (None, 0.04)
    assert search.held == [wiki / PAGE]
    assert len(gateway.sessions[0].prompts) == 1
    assert gateway.sessions[0].closed


async def test_a_relative_or_missing_choice_is_a_failed_read(
    heartbeat_config, reader, prompts, wiki
):
    for chosen in (Path("notes/loose.md"), wiki / "gone.md"):
        gateway = FakeClaudeGateway()
        gateway.script("heartbeat", choice(chosen, cost=0.02), prediction(), read())
        result, cost = await build(gateway, heartbeat_config, reader, prompts, wiki).run(
            ReadStart(page=None, steer=None), "H-1"
        )
        assert (result, cost) == (None, 0.02)
        assert len(gateway.sessions[0].prompts) == 1


async def test_an_unparsed_choice_is_a_failed_read_with_its_cost(
    heartbeat_config, reader, prompts, wiki
):
    gateway = FakeClaudeGateway()
    gateway.script("heartbeat", reply("The page about urns.", cost=0.03), prediction(), read())
    result, cost = await build(gateway, heartbeat_config, reader, prompts, wiki).run(
        ReadStart(page=None, steer=None), "H-1"
    )
    assert (result, cost) == (None, 0.03)
    assert len(gateway.sessions[0].prompts) == 1


@pytest.mark.parametrize("text", ["QUIET", "  QUIET.\n", "```\nQUIET\n```"])
async def test_quiet_sentinel_is_the_quiet_outcome(
    text: str, heartbeat_config, reader, prompts, wiki
):
    gateway = FakeClaudeGateway()
    gateway.script("heartbeat", choice(wiki / PAGE), prediction(), reply(text, cost=0.02))
    result, cost = await build(gateway, heartbeat_config, reader, prompts, wiki).run(
        ReadStart(page=None, steer=None), "H-1"
    )
    assert (result.outcome, cost) == (QUIET, 0.02)


async def test_json_in_prose_and_a_fence_parses(heartbeat_config, reader, prompts, wiki):
    gateway = FakeClaudeGateway()
    [*_, body] = read(outcome="finding", importance=4)
    fenced = f"I read the page. Here is my reply:\n```json\n{body.result}\n```\nDone."
    gateway.script("heartbeat", choice(wiki / PAGE), prediction(), reply(fenced))
    result, _ = await build(gateway, heartbeat_config, reader, prompts, wiki).run(
        ReadStart(page=None, steer=None), "H-1"
    )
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
    gateway.script("heartbeat", choice(wiki / PAGE), prediction(), reply(text, cost=0.07))
    records: list[tuple[str, str]] = []
    sink = logger.add(
        lambda message: records.append(
            (message.record["level"].name, message.record["message"])
        ),
        level="DEBUG",
    )
    try:
        tick_ = build(gateway, heartbeat_config, reader, prompts, wiki)
        result, cost = await tick_.run(ReadStart(page=None, steer=None), "H-1")
    finally:
        logger.remove(sink)
    assert (result, cost) == (None, 0.07)
    [session] = gateway.sessions
    assert len(session.prompts) == 3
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
    gateway.script(
        "heartbeat", choice(wiki / PAGE), reply("I expect a lot.", cost=0.01), read()
    )
    result, cost = await build(gateway, heartbeat_config, reader, prompts, wiki).run(
        ReadStart(page=None, steer=None), "H-1"
    )
    assert (result, cost) == (None, 0.01)
    assert len(gateway.sessions[0].prompts) == 2


async def test_failing_concerns_is_a_failed_read(
    heartbeat_config, reader, prompts, wiki
):
    gateway = FakeClaudeGateway()

    async def broken() -> str:
        raise RuntimeError("no concerns")

    failing = build(gateway, heartbeat_config, reader, prompts, wiki, broken)
    assert await failing.run(ReadStart(page=None, steer=None), "H-1") == (None, None)
    assert gateway.opens == []
