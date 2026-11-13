import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.config.heartbeat_config import HeartbeatConfig
from jarvis.contracts import ConversationEnded, ConversationStarted, HeartbeatTicked
from jarvis.heartbeat import Heartbeat
from jarvis.heartbeat.admission_policy import AdmissionPolicy
from jarvis.heartbeat.curiosity import Curiosity
from jarvis.heartbeat.heartbeat import POLL_S, PROPOSAL_TTL_S
from jarvis.heartbeat.wiki_picker import WikiPicker
from jarvis.heartbeat.wiki_read_tick import WikiReadTick
from jarvis.heartbeat.wiki_topics import WikiTopics
from jarvis.intentions.intention_store import IntentionStore
from jarvis.memory.conversation_store import ConversationStore
from jarvis.memory.database import Database
from jarvis.memory.heartbeat_log import HeartbeatLog
from jarvis.memory.kv_store import KvStore
from jarvis.memory.memory_repository import MemoryRepository
from jarvis.memory.personality_store import PersonalityStore
from jarvis.memory.turn_log import TurnLog
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.wiki import WikiReader
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder
from tests.heartbeat.conftest import PAGES, SECTIONS
from tests.heartbeat.samples import (
    APPRAISAL,
    GIST,
    Faces,
    Proposals,
    concerns,
    finding,
    human,
    no_interest,
    prediction,
    reply,
    tick,
)
from tests.memory.samples import turn

MIN = 60.0
CONFIG = JarvisConfig.load(Path("config/jarvis.yaml"))


def policy_for(run_dir: Path) -> WorkerPolicy:
    workers = CONFIG.workers.model_copy(update={"deny_read": [], "trusted_folders": []})
    paths = CONFIG.paths.model_copy(
        update={"data_dir": run_dir / "data", "config_dir": run_dir / "config"}
    )
    return WorkerPolicy(workers, paths, run_dir)
ENDED = ConversationEnded(ts=0.0, conversation_id="C-1", started_ts=0.0, ended_ts=0.0, n_turns=1)
KNIGHT = "Risk is measurable; uncertainty in the strong sense is not."


class NoDocuments:
    """`DocumentPicker` stand-in that offers no document."""

    async def next_document(self, subject: str | None, exclude: set[str]) -> Path | None:
        """Returns None for every subject."""
        return None


def build(
    config: HeartbeatConfig,
    wiki: Path,
    reader: WikiReader,
    prompts: PromptLibrary,
    database: Database,
    log: HeartbeatLog,
    kv: KvStore,
    memories: MemoryRepository,
    personality: PersonalityStore,
    source_weight: float,
) -> SimpleNamespace:
    gateway = FakeClaudeGateway()
    bus = EventBus(asyncio.get_running_loop())
    proposals = Proposals()
    turns = TurnLog(database, FakeEmbedder())
    waits: list[tuple[str, str, str]] = []

    async def wait(source: str, ref: str, text: str):
        waits.append((source, ref, text))

    heartbeat = Heartbeat(
        AdmissionPolicy(config),
        Curiosity(
            WikiPicker(reader, log, kv, memories, config.reread_after_h, no_interest, 0.7, 0),
            NoDocuments(),
            IntentionStore(database),
            lambda: False,
            0.0,
            0,
        ),
        WikiReadTick(
            gateway,
            config,
            reader,
            prompts,
            concerns,
            wiki,
            WikiTopics(wiki, lambda: SECTIONS, FakeEmbedder(), 0.8),
            policy_for(wiki.parent),
        ),
        log,
        proposals,
        Faces(human(True)),
        gateway,
        turns,
        personality,
        bus,
        config,
        source_weight,
        wait=wait,
    )
    return SimpleNamespace(
        heartbeat=heartbeat,
        gateway=gateway,
        bus=bus,
        proposals=proposals,
        turns=turns,
        waits=waits,
        database=database,
        wiki=wiki,
    )


@pytest.fixture
async def parts(
    heartbeat_config: HeartbeatConfig,
    config: JarvisConfig,
    wiki: Path,
    reader: WikiReader,
    prompts: PromptLibrary,
    database: Database,
    log: HeartbeatLog,
    kv: KvStore,
    memories: MemoryRepository,
    personality: PersonalityStore,
) -> SimpleNamespace:
    weight = config.character.appraisal["source_weight"]["heartbeat_read"]
    return build(
        heartbeat_config, wiki, reader, prompts, database, log, kv, memories, personality, weight
    )


async def rows(database: Database, table: str) -> list[dict]:
    result = await database.run(
        lambda connection: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
    )
    return [dict(row) for row in result]


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


async def stop(run: asyncio.Task):
    run.cancel()
    await asyncio.wait([run])


async def last_turn_ends_at(parts: SimpleNamespace, t_end: float):
    await ConversationStore(parts.database).open("C-1", t_end - 10.0)
    await parts.turns.append(turn("T-1", "C-1", t_end - 1.0, "Hello."))


async def test_rejected_admission_opens_no_session(parts: SimpleNamespace):
    now = time.time()
    await last_turn_ends_at(parts, now - 2 * MIN)
    assert await parts.heartbeat.step(now) == pytest.approx(3 * MIN)
    parts.gateway.denied.add("heartbeat")
    await parts.heartbeat.step(now + 10 * MIN)
    assert parts.gateway.opens == []
    assert await rows(parts.database, "heartbeat_log") == []


async def test_quiet_tick_writes_one_row_with_its_gist_and_publishes_it(parts: SimpleNamespace):
    parts.gateway.script("heartbeat", *tick(cost=0.01))
    ticks = parts.bus.subscribe(HeartbeatTicked)
    now = time.time()
    await parts.heartbeat.step(now)
    [row] = await rows(parts.database, "heartbeat_log")
    event = await asyncio.wait_for(anext(ticks.__aiter__()), 1.0)
    assert event.record.tick_id == row["tick_id"]
    assert (row["outcome"], row["page"], row["ts"]) == ("quiet", PAGES[0], now)
    assert row["cost_usd"] == 0.01
    assert event.record.gist.text == GIST["text"]
    assert row["gist_ingested"] == 0
    [opened] = parts.gateway.opens
    assert (opened["role"], opened["job_id"]) == ("heartbeat", row["tick_id"])
    assert parts.proposals.proposals == []


async def test_tick_stores_a_graded_prediction_and_one_weighted_appraisal(
    parts: SimpleNamespace,
):
    (parts.wiki / PAGES[0]).write_text(
        f'---\ntitle: "Knight"\ncategory: "Measurement"\n---\n\n# Knight\n\n{KNIGHT}\n'
    )
    quote = "uncertainty in the strong   sense"
    parts.gateway.script("heartbeat", *tick(grade="miss", quote=quote, appraisal=APPRAISAL))
    await parts.heartbeat.step(time.time())
    [row] = await rows(parts.database, "heartbeat_log")
    [prediction] = await rows(parts.database, "predictions")
    [appraisal] = await rows(parts.database, "appraisals")
    assert prediction["prediction_id"] == row["prediction_id"]
    assert (prediction["outcome"], prediction["quote_verified"]) == ("miss", 1)
    assert prediction["evidence_quote"] == "uncertainty in the strong   sense"
    assert prediction["source_ref"] == PAGES[0]
    assert prediction["topic"] == "Measurement"
    assert appraisal["appraisal_id"] == row["appraisal_id"]
    assert (appraisal["source_kind"], appraisal["source_ref"]) == ("heartbeat_read", PAGES[0])
    assert appraisal["weight"] == pytest.approx(0.3 * 1.5)
    assert (appraisal["prediction_id"], appraisal["prediction_outcome"]) == (
        prediction["prediction_id"],
        "miss",
    )


async def test_grade_with_a_quote_absent_from_the_page_is_refused(parts: SimpleNamespace):
    (parts.wiki / PAGES[0]).write_text(f"# Knight\n\n{KNIGHT}\n")
    parts.gateway.script(
        "heartbeat", *tick(grade="hit", quote="probability is all there is", appraisal=APPRAISAL)
    )
    await parts.heartbeat.step(time.time())
    [prediction] = await rows(parts.database, "predictions")
    [appraisal] = await rows(parts.database, "appraisals")
    assert (prediction["outcome"], prediction["graded_ts"]) == (None, None)
    assert appraisal["prediction_outcome"] is None


async def test_finding_worth_saying_at_8_proposes_a_priority_1_injection(
    parts: SimpleNamespace,
):
    parts.gateway.script("heartbeat", *finding(importance=8, worth_saying=True))
    now = time.time()
    await parts.heartbeat.step(now)
    [row] = await rows(parts.database, "heartbeat_log")
    [proposal] = parts.proposals.proposals
    assert (proposal.source, proposal.source_ref) == ("heartbeat", row["tick_id"])
    assert proposal.priority == 1
    assert proposal.injection.kind == "heartbeat"
    assert proposal.injection.lines == ["[Context]: Tell Denis the two puzzles share a cause."]
    assert proposal.injection.source_ref == row["tick_id"]
    assert proposal.evidence_ids == [PAGES[0]]
    assert proposal.expires_ts == now + PROPOSAL_TTL_S
    assert row["proposal_id"] == proposal.proposal_id
    assert (row["outcome"], row["importance"]) == ("finding", 8)


async def test_finding_at_5_stays_in_the_log(parts: SimpleNamespace):
    parts.gateway.script("heartbeat", *finding(importance=5, worth_saying=True))
    await parts.heartbeat.step(time.time())
    [row] = await rows(parts.database, "heartbeat_log")
    assert (row["outcome"], row["importance"], row["proposal_id"]) == ("finding", 5, None)
    assert row["summary"] == "The page links two puzzles."
    assert parts.proposals.proposals == []


async def test_a_finding_below_the_bar_waits_on_the_shelf(parts: SimpleNamespace):
    parts.gateway.script("heartbeat", *finding(importance=5, worth_saying=True))
    await parts.heartbeat.step(time.time())
    [row] = await rows(parts.database, "heartbeat_log")
    assert parts.waits == [("heartbeat", row["tick_id"], "The page links two puzzles.")]
    assert parts.proposals.proposals == []


async def test_a_finding_not_worth_saying_stays_off_the_shelf(parts: SimpleNamespace):
    parts.gateway.script("heartbeat", *finding(importance=5, worth_saying=False))
    await parts.heartbeat.step(time.time())
    assert parts.waits == []


async def test_a_finding_above_the_bar_is_proposed_and_not_kept(parts: SimpleNamespace):
    parts.gateway.script("heartbeat", *finding(importance=8, worth_saying=True))
    await parts.heartbeat.step(time.time())
    assert len(parts.proposals.proposals) == 1
    assert parts.waits == []


async def test_challenging_work_page_raises_the_finding_by_2(parts: SimpleNamespace):
    page = "AmbiguityWiki/wiki/sources/x.md"
    (parts.wiki / page).write_text("# A wiki work\n")
    for other in PAGES:
        (parts.wiki / other).unlink()
    parts.gateway.script(
        "heartbeat",
        *tick(outcome="finding", importance=6, worth_saying=True, relation="challenges"),
    )
    await parts.heartbeat.step(time.time())
    [row] = await rows(parts.database, "heartbeat_log")
    assert row["importance"] == 8
    assert len(parts.proposals.proposals) == 1


async def test_ticks_write_nothing_to_memories(parts: SimpleNamespace):
    parts.gateway.script("heartbeat", *finding(importance=8, worth_saying=True))
    parts.gateway.script("heartbeat", *tick())
    now = time.time()
    await parts.heartbeat.step(now)
    await parts.heartbeat.step(now + 30 * MIN)
    assert len(await rows(parts.database, "heartbeat_log")) == 2
    assert await rows(parts.database, "memories") == []


class GateDown(Proposals):
    """`ProposalPort` stand-in whose gate raises."""

    async def propose_speech(self, proposal):
        """Raises `RuntimeError` for every proposal."""
        raise RuntimeError("the gate is down")


async def test_a_raise_after_the_prediction_records_aborted_and_keeps_the_prediction(
    parts: SimpleNamespace,
):
    parts.heartbeat._proposals = GateDown()
    parts.gateway.script("heartbeat", *finding(importance=8, worth_saying=True))
    await parts.heartbeat.step(time.time())
    [row] = await rows(parts.database, "heartbeat_log")
    assert row["outcome"] == "aborted"
    assert len(await rows(parts.database, "predictions")) == 1


async def test_an_appraisal_with_salience_4_stores_the_read_without_it(
    parts: SimpleNamespace,
):
    parts.gateway.script("heartbeat", *tick(appraisal={**APPRAISAL, "salience": 4}))
    await parts.heartbeat.step(time.time())
    [row] = await rows(parts.database, "heartbeat_log")
    [prediction] = await rows(parts.database, "predictions")
    assert (row["outcome"], row["appraisal_id"]) == ("quiet", None)
    assert prediction["prediction_id"] == row["prediction_id"]
    assert await rows(parts.database, "appraisals") == []


async def test_unparsed_reply_logs_an_aborted_tick_with_its_cost(parts: SimpleNamespace):
    parts.gateway.script("heartbeat", prediction(), reply("I read it and liked it.", cost=0.084))
    await parts.heartbeat.step(time.time())
    [row] = await rows(parts.database, "heartbeat_log")
    assert (row["outcome"], row["page"], row["summary"]) == ("aborted", PAGES[0], None)
    assert (row["cost_usd"], row["gist"], row["proposal_id"]) == (0.084, None, None)
    assert await rows(parts.database, "predictions") == []
    assert parts.proposals.proposals == []


async def test_quiet_sentinel_stores_an_ungraded_prediction(parts: SimpleNamespace):
    parts.gateway.script("heartbeat", prediction(), reply("QUIET"))
    await parts.heartbeat.step(time.time())
    [row] = await rows(parts.database, "heartbeat_log")
    [stored] = await rows(parts.database, "predictions")
    assert (row["outcome"], row["gist"], row["prediction_id"]) == (
        "quiet",
        None,
        stored["prediction_id"],
    )
    assert stored["outcome"] is None


async def test_missed_ticks_coalesce_into_one(parts: SimpleNamespace):
    parts.gateway.script("heartbeat", *finding(importance=5, worth_saying=False))
    parts.gateway.script("heartbeat", *finding(importance=5, worth_saying=False))
    now = time.time()
    await parts.heartbeat.step(now)
    await parts.heartbeat.step(now + 5 * 3600)
    await parts.heartbeat.step(now + 5 * 3600 + 1)
    assert len(parts.gateway.opens) == 2


async def test_attempt_without_a_due_page_is_refunded(parts: SimpleNamespace):
    for page in PAGES[1:]:
        (parts.wiki / page).unlink()
    parts.gateway.script("heartbeat", *finding(importance=5, worth_saying=False))
    parts.gateway.script("heartbeat", *finding(importance=5, worth_saying=False))
    now = time.time()
    await parts.heartbeat.step(now)
    assert await parts.heartbeat.step(now + 21 * MIN) == POLL_S
    assert len(parts.gateway.opens) == 1
    (parts.wiki / "PoliticalRiskWiki/wiki/sources/new.md").write_text("# New\n")
    await parts.heartbeat.step(now + 22 * MIN)
    assert len(parts.gateway.opens) == 2


async def test_backoff_doubles_to_4x_and_conversation_end_resets_it(parts: SimpleNamespace):
    for _ in range(5):
        parts.gateway.script("heartbeat", *tick())
    ts = time.time() + 3600
    await parts.heartbeat.step(ts)
    for interval in (40, 80, 80):
        before = len(parts.gateway.opens)
        await parts.heartbeat.step(ts + (interval - 1) * MIN)
        assert len(parts.gateway.opens) == before
        ts += (interval + 1) * MIN
        await parts.heartbeat.step(ts)
        assert len(parts.gateway.opens) == before + 1
    run = asyncio.create_task(parts.heartbeat.run())
    await settle()
    parts.bus.publish(ENDED)
    await settle()
    await parts.heartbeat.step(ts + 21 * MIN)
    assert len(parts.gateway.opens) == 5
    await stop(run)


async def test_no_tick_while_a_conversation_is_open(parts: SimpleNamespace):
    parts.gateway.script("heartbeat", *tick())
    now = time.time()
    await last_turn_ends_at(parts, now - 2 * MIN)
    run = asyncio.create_task(parts.heartbeat.run())
    await settle()
    parts.bus.publish(ConversationStarted(ts=now, conversation_id="C-1"))
    await settle()
    await parts.heartbeat.step(now + 3600)
    assert parts.gateway.opens == []
    parts.bus.publish(ENDED)
    await settle()
    await parts.heartbeat.step(now + 3600)
    assert len(parts.gateway.opens) == 1
    await stop(run)


async def test_disabled_heartbeat_returns_at_once(
    heartbeat_config, wiki, reader, prompts, database, log, kv, memories, personality
):
    disabled = heartbeat_config.model_copy(update={"enabled": False})
    parts = build(disabled, wiki, reader, prompts, database, log, kv, memories, personality, 0.3)
    await asyncio.wait_for(parts.heartbeat.run(), 1.0)
    assert parts.gateway.opens == []


async def test_parallel_reads_run_in_one_tick(
    heartbeat_config, wiki, reader, prompts, database, log, kv, memories, personality
):
    parallel = heartbeat_config.model_copy(update={"parallel": 2})
    parts = build(parallel, wiki, reader, prompts, database, log, kv, memories, personality, 0.3)
    parts.gateway.script("heartbeat", *tick())
    parts.gateway.script("heartbeat", *tick())
    ticks = parts.bus.subscribe(HeartbeatTicked)
    await parts.heartbeat.step(time.time())
    [first, second] = await rows(parts.database, "heartbeat_log")
    assert first["page"] != second["page"]
    events = [await asyncio.wait_for(anext(ticks.__aiter__()), 1.0) for _ in range(2)]
    assert len({event.record.tick_id for event in events}) == 2
