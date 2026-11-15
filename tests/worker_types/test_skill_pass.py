import asyncio
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jarvis.bus import EventBus
from jarvis.config.worker_types_config import WorkerTypesConfig
from jarvis.contracts import MaintenanceFinished, WorkerTaskRecord
from jarvis.personality.prompt_library import PromptLibrary
from jarvis.sdk.assistant_text import AssistantText
from jarvis.sdk.run_result import RunResult
from jarvis.sleep.sentence_checker import SentenceCheck
from jarvis.worker_types import skill_pass
from jarvis.worker_types.skill_escalation import SkillEscalation
from jarvis.worker_types.skill_pass import LAST_KEY, SkillPass
from jarvis.worker_types.skill_verify import SkillVerify
from jarvis.worker_types.task_case import TaskCase
from jarvis.worker_types.worker_type import WorkerType
from jarvis.worker_types.worker_type_store import WorkerTypeStore
from jarvis.workers.escalation_result import EscalationResult
from tests.fakes import FakeClaudeGateway
from tests.fakes.owner import owner
from tests.sleep.samples import reply, verdicts

PROMPTS = Path(__file__).parents[2] / "config" / "prompts"
NOW = 1_762_809_240.0
DAY = 86_400.0
INPUT = "the pass input"
FOCUSED = "the item input"
NEW = {
    "name": "email-drafts",
    "when": "Drafting an email from the owner's notes.",
    "skill": "## The work\nDraft the email.",
    "tasks": ["K-1", "K-2", "K-3"],
    "reason": "one repeated kind",
    "citations": [{"rule": "Draft the email.", "tasks": ["K-1", "K-2", "K-3"]}],
}
OWNER_CITE = {"task": "K-1", "quote": "Sketch the bracket."}


def revision(skill: str, citations: list[dict], when: str | None = None) -> dict:
    draft = {
        "type": "email-drafts",
        "skill": skill,
        "tasks": ["K-1"],
        "citations": citations,
        "reason": "his correction",
    }
    if when is not None:
        draft["when"] = when
    return {"new": [], "revise": [draft], "escalate": []}


class FakeEvidence:
    """Stand-in for `TaskEvidence` that serves the cases and blocks it was given."""

    def __init__(self, cases: list[TaskCase]):
        self._cases = cases

    async def cases(self, since_ts: float, kinds: list[WorkerType]) -> list[TaskCase]:
        """Returns the cases it holds."""
        return self._cases

    def message(self, cases: list[TaskCase], kinds: list[WorkerType]) -> str:
        """Returns the pass input."""
        return INPUT

    def focus(
        self, item: SkillEscalation, cases: list[TaskCase], kinds: list[WorkerType]
    ) -> str:
        """Returns the escalated item's input."""
        return FOCUSED

    def blocks(
        self, task_ids: list[str], cases: list[TaskCase], kinds: list[WorkerType]
    ) -> str:
        """Returns the blocks of the cited tasks."""
        return "the cited blocks"


class FakeKv:
    """Dict-backed `KvStore`."""

    def __init__(self, values: dict[str, str] | None = None):
        self.values = dict(values or {})

    async def get(self, key: str) -> str | None:
        """Returns the value stored under `key`, or None when it is absent."""
        return self.values.get(key)

    async def set(self, key: str, value: str):
        """Stores `value` under `key`."""
        self.values[key] = value


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> float:
    monkeypatch.setattr(skill_pass, "time", SimpleNamespace(time=lambda: NOW))
    return NOW


def settings(**overrides: Any) -> WorkerTypesConfig:
    values = {
        "window_days": 30,
        "max_tasks": 60,
        "max_input_chars": 300000,
        "min_tasks": 3,
        "min_days": 2,
        "max_new": 2,
        "max_revisions": 5,
        "max_escalations": 2,
        "max_skill_chars": 6000,
        "menu_max": 12,
        "budget_usd": 3.5,
    }
    return WorkerTypesConfig(**{**values, **overrides})


def case(
    task_id: str,
    worker_type: str | None = None,
    finished_ts: float = 600.0,
    day: date = date(2026, 11, 10),
    started_words: str = "Sketch the bracket.",
) -> TaskCase:
    return TaskCase(
        record=WorkerTaskRecord(
            task_id=task_id,
            conversation_id="C-1",
            origin_turn_id=None,
            question="Sketch the bracket.",
            effort="low",
            created_ts=400.0,
            started_by="quick",
            said="Sketch the bracket.",
            owner_started=True,
            worker_type=worker_type,
            status="done",
            started_ts=401.0,
            finished_ts=finished_ts,
            speech=None,
            detail=None,
            sources=[],
            cost_usd=None,
            error=None,
            injected_ids=[],
        ),
        messages=[],
        owner_words=[],
        day=day,
        started_words=started_words,
    )


def skill_passes(
    tmp_path: Path,
    gateway: FakeClaudeGateway,
    cases: list[TaskCase],
    kv: FakeKv,
    bus: EventBus,
    config: WorkerTypesConfig,
    store: WorkerTypeStore | None = None,
    escalate=None,
    evidence: FakeEvidence | None = None,
) -> SkillPass:
    evidence = evidence or FakeEvidence(cases)
    return SkillPass(
        gateway,
        store or WorkerTypeStore(tmp_path / "worker_types", 6000),
        evidence,
        SkillVerify(
            SentenceCheck(
                gateway, PromptLibrary(PROMPTS, tmp_path / "run", owner(), "Jarvis"), 0.5
            ),
            evidence,
            owner(),
            config,
        ),
        kv,
        bus,
        config,
        lambda: tmp_path / "skill_pass.md",
        tmp_path / "run",
        escalate,
        None,
    )


def kind_store(tmp_path: Path) -> WorkerTypeStore:
    store = WorkerTypeStore(tmp_path / "worker_types", 6000)
    store.create(
        "email-drafts",
        "Email drafts",
        "Drafting an email from the owner's notes.",
        "## The work\nDraft the email.",
        [],
        100.0,
    )
    return store


def three_cases() -> list[TaskCase]:
    return [
        case("K-1", day=date(2026, 11, 10)),
        case("K-2", day=date(2026, 11, 11)),
        case("K-3", day=date(2026, 11, 10)),
    ]


async def test_a_pass_with_no_finished_task_stays_idle(tmp_path: Path, clock: float):
    gateway = FakeClaudeGateway()
    kv = FakeKv({LAST_KEY: str(NOW)})

    await skill_passes(
        tmp_path,
        gateway,
        [case("K-1", finished_ts=NOW - DAY)],
        kv,
        EventBus(asyncio.get_running_loop()),
        settings(),
    ).run()

    assert gateway.opens == []
    assert kv.values == {LAST_KEY: str(NOW)}


async def test_a_pass_writes_a_new_type_resting_on_three_tasks(tmp_path: Path, clock: float):
    gateway = FakeClaudeGateway()
    gateway.script("skills", reply({"new": [NEW], "revise": [], "escalate": []}))
    gateway.script("verifier", reply(verdicts(1)))
    store = WorkerTypeStore(tmp_path / "worker_types", 6000)
    kv = FakeKv()
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(MaintenanceFinished)

    await skill_passes(
        tmp_path, gateway, three_cases(), kv, bus, settings(), store=store
    ).run()

    kind = store.get("email-drafts")
    assert (kind.version, kind.tasks) == (1, ["K-1", "K-2", "K-3"])
    assert (kind.name, kind.when, kind.skill) == (NEW["name"], NEW["when"], NEW["skill"])
    assert kv.values == {LAST_KEY: str(NOW)}
    subscription.close()
    [finished] = [event async for event in subscription]
    assert finished.summary == (
        "Read 3 tasks, wrote 1 new worker types, revised 0 and escalated 0."
    )


async def test_a_new_type_with_two_tasks_is_dropped(tmp_path: Path, clock: float):
    gateway = FakeClaudeGateway()
    gateway.script(
        "skills",
        reply({"new": [{**NEW, "tasks": ["K-1", "K-2"]}], "revise": [], "escalate": []}),
    )
    store = WorkerTypeStore(tmp_path / "worker_types", 6000)
    cases = [case("K-1"), case("K-2", day=date(2026, 11, 11))]

    await skill_passes(
        tmp_path,
        gateway,
        cases,
        FakeKv(),
        EventBus(asyncio.get_running_loop()),
        settings(),
        store=store,
    ).run()

    assert [opened["role"] for opened in gateway.opens] == ["skills"]
    assert store.all() == []


async def test_a_revision_with_a_cited_line_writes_version_2(tmp_path: Path, clock: float):
    gateway = FakeClaudeGateway()
    store = kind_store(tmp_path)
    gateway.script(
        "skills",
        reply(
            revision(
                "## The work\nDraft the email from the thread.",
                [
                    {
                        "rule": "Draft the email from the thread.",
                        "task": "K-1",
                        "quote": "Sketch the bracket.",
                    },
                    {"rule": "Draft the email.", **OWNER_CITE},
                ],
            )
        ),
    )
    gateway.script("verifier", reply(verdicts(1)))
    gateway.script("verifier", reply(verdicts(1)))
    kv = FakeKv()

    await skill_passes(
        tmp_path,
        gateway,
        [case("K-1", worker_type="email-drafts", finished_ts=200.0)],
        kv,
        EventBus(asyncio.get_running_loop()),
        settings(),
        store=store,
    ).run()

    kind = store.get("email-drafts")
    assert (kind.version, kind.skill) == (2, "## The work\nDraft the email from the thread.")
    assert kind.updated_ts == NOW
    assert (store.root / "email-drafts" / "history" / "v1.md").exists()
    assert kv.values == {LAST_KEY: str(NOW)}


async def test_a_revision_equal_to_the_current_text_writes_nothing(
    tmp_path: Path, clock: float
):
    gateway = FakeClaudeGateway()
    store = kind_store(tmp_path)
    gateway.script(
        "skills",
        reply(
            revision(
                "## The work\nDraft the email.\nAlways cc the team.",
                [{"rule": "Always cc the team.", **OWNER_CITE}],
            )
        ),
    )
    gateway.script("verifier", reply(verdicts(1, unsupported=[0])))
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(MaintenanceFinished)

    await skill_passes(
        tmp_path,
        gateway,
        [case("K-1", worker_type="email-drafts", finished_ts=200.0)],
        FakeKv(),
        bus,
        settings(),
        store=store,
    ).run()

    kind = store.get("email-drafts")
    assert (kind.version, kind.updated_ts) == (1, 100.0)
    assert not (store.root / "email-drafts" / "history").exists()
    subscription.close()
    [finished] = [event async for event in subscription]
    assert "revised 0" in finished.summary


async def test_a_too_long_revision_writes_nothing(tmp_path: Path, clock: float):
    gateway = FakeClaudeGateway()
    store = kind_store(tmp_path)
    new = "Always cc the team on every reply you draft."
    gateway.script(
        "skills", reply(revision("## The work\n" + new, [{"rule": new, **OWNER_CITE}]))
    )
    gateway.script("verifier", reply(verdicts(1)))

    await skill_passes(
        tmp_path,
        gateway,
        [case("K-1", worker_type="email-drafts", finished_ts=200.0)],
        FakeKv(),
        EventBus(asyncio.get_running_loop()),
        settings(max_skill_chars=60),
        store=store,
    ).run()

    kind = store.get("email-drafts")
    assert (kind.version, kind.skill) == (1, "## The work\nDraft the email.")
    assert not (store.root / "email-drafts" / "history").exists()


async def test_an_existing_folder_keeps_its_file(
    tmp_path: Path, clock: float, monkeypatch: pytest.MonkeyPatch
):
    gateway = FakeClaudeGateway()
    gateway.script("skills", reply({"new": [NEW], "revise": [], "escalate": []}))
    gateway.script("verifier", reply(verdicts(1)))
    store = WorkerTypeStore(tmp_path / "worker_types", 6000)
    owner_file = "---\nname: Mine\nwhen: My own.\n---\nOWNER TEXT\n"
    original = SkillVerify.kept

    async def kept(self, *args, **kwargs):
        folder = store.root / "email-drafts"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(owner_file)
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(SkillVerify, "kept", kept)
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(MaintenanceFinished)

    await skill_passes(
        tmp_path, gateway, three_cases(), FakeKv(), bus, settings(), store=store
    ).run()

    assert (store.root / "email-drafts" / "SKILL.md").read_text() == owner_file
    subscription.close()
    [finished] = [event async for event in subscription]
    assert "wrote 0" in finished.summary


async def test_an_unreadable_reply_leaves_the_stamp(tmp_path: Path, clock: float):
    gateway = FakeClaudeGateway()
    gateway.script(
        "skills",
        [
            AssistantText(text="no JSON here"),
            RunResult(
                session_id="s-1",
                num_turns=1,
                cost_usd=0.01,
                stop_reason="end_turn",
                is_error=False,
                result=None,
            ),
        ],
    )
    store = WorkerTypeStore(tmp_path / "worker_types", 6000)
    kv = FakeKv({LAST_KEY: "600.0"})

    await skill_passes(
        tmp_path,
        gateway,
        [case("K-1", finished_ts=601.0)],
        kv,
        EventBus(asyncio.get_running_loop()),
        settings(),
        store=store,
    ).run()

    assert store.all() == []
    assert kv.values == {LAST_KEY: "600.0"}


async def test_an_escalated_item_is_answered_by_opus(tmp_path: Path, clock: float):
    gateway = FakeClaudeGateway()
    store = kind_store(tmp_path)
    requests = []
    opus = {
        "type": "email-drafts",
        "when": "Drafting an email from the owner's notes.",
        "skill": "## The work\nOpus's whole text.",
        "tasks": ["K-1"],
        "citations": [
            {"rule": "Opus's whole text.", "task": "K-1", "quote": "Sketch the bracket."},
            {"rule": "Draft the email.", **OWNER_CITE},
        ],
        "reason": "deep",
    }

    async def escalate(request):
        requests.append(request)
        return EscalationResult(
            escalation_id=request.escalation_id, answer=json.dumps(opus), cost_usd=0.02
        )

    gateway.script(
        "skills",
        reply(
            {
                "new": [],
                "revise": [
                    {
                        "type": "email-drafts",
                        "skill": "## The work\nThe pass text.",
                        "tasks": ["K-1"],
                        "citations": [
                            {
                                "rule": "The pass text.",
                                "task": "K-1",
                                "quote": "Sketch the bracket.",
                            }
                        ],
                        "reason": "a correction",
                    }
                ],
                "escalate": [
                    {
                        "item": "email-drafts",
                        "tasks": ["K-1"],
                        "question": "How should it read?",
                        "reason": "subtle",
                    }
                ],
            }
        ),
    )
    gateway.script("verifier", reply(verdicts(1)))
    gateway.script("verifier", reply(verdicts(1)))
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(MaintenanceFinished)

    await skill_passes(
        tmp_path,
        gateway,
        [case("K-1", worker_type="email-drafts", finished_ts=200.0)],
        FakeKv(),
        bus,
        settings(),
        store=store,
        escalate=escalate,
    ).run()

    kind = store.get("email-drafts")
    assert (kind.version, kind.skill) == (2, opus["skill"])
    [request] = requests
    assert request.origin_role == "skills"
    assert request.evidence.startswith(FOCUSED)
    assert "whole revised text" in request.evidence
    subscription.close()
    [finished] = [event async for event in subscription]
    assert "escalated 1" in finished.summary


async def test_max_new_and_max_revisions_stop_the_loop(tmp_path: Path, clock: float):
    gateway = FakeClaudeGateway()
    store = WorkerTypeStore(tmp_path / "worker_types", 6000)
    for slug in ("email-drafts", "reply-drafts"):
        store.create(slug, slug, "A kind of work.", "## The work\nDraft it.", [], 100.0)
    new_line = "Draft the email from the thread."

    def revision_of(slug: str, task: str) -> dict:
        return {
            "type": slug,
            "skill": f"## The work\n{new_line}",
            "tasks": [task],
            "citations": [{"rule": new_line, "task": task, "quote": "Sketch the bracket."}],
            "reason": "his correction",
        }

    gateway.script(
        "skills",
        reply(
            {
                "new": [
                    {**NEW, "name": "first-type"},
                    {
                        **NEW,
                        "name": "second-type",
                        "tasks": ["K-4", "K-5", "K-6"],
                        "citations": [
                            {"rule": "Draft the email.", "tasks": ["K-4", "K-5", "K-6"]}
                        ],
                    },
                ],
                "revise": [
                    revision_of("email-drafts", "K-7"),
                    revision_of("reply-drafts", "K-8"),
                ],
                "escalate": [],
            }
        ),
    )
    gateway.script("verifier", reply(verdicts(1)))
    gateway.script("verifier", reply(verdicts(1)))
    cases = [
        *three_cases(),
        case("K-4", day=date(2026, 11, 12)),
        case("K-5", day=date(2026, 11, 13)),
        case("K-6", day=date(2026, 11, 12)),
        case("K-7", worker_type="email-drafts", finished_ts=200.0),
        case("K-8", worker_type="reply-drafts", finished_ts=200.0),
    ]

    await skill_passes(
        tmp_path,
        gateway,
        cases,
        FakeKv(),
        EventBus(asyncio.get_running_loop()),
        settings(max_new=1, max_revisions=1),
        store=store,
    ).run()

    assert sorted(kind.slug for kind in store.all()) == [
        "email-drafts",
        "first-type",
        "reply-drafts",
    ]
    assert store.get("email-drafts").version == 2
    assert store.get("reply-drafts").version == 1


async def test_a_repeated_when_with_surrounding_spaces_writes_nothing(
    tmp_path: Path, clock: float
):
    gateway = FakeClaudeGateway()
    store = WorkerTypeStore(tmp_path / "worker_types", 6000)
    store.create(
        "email-drafts",
        "Email drafts",
        "  Drafting an email.  ",
        "## The work\nDraft the email.",
        [],
        100.0,
    )
    gateway.script("skills", reply(revision("## The work\nDraft the email.", [])))

    await skill_passes(
        tmp_path,
        gateway,
        [case("K-1", worker_type="email-drafts", finished_ts=200.0)],
        FakeKv(),
        EventBus(asyncio.get_running_loop()),
        settings(),
        store=store,
    ).run()

    kind = store.get("email-drafts")
    assert (kind.version, kind.updated_ts) == (1, 100.0)
    assert not (store.root / "email-drafts" / "history").exists()
    assert gateway.opens[1:] == []


async def test_maintenance_finished_is_published(tmp_path: Path, clock: float):
    gateway = FakeClaudeGateway()
    gateway.script("skills", reply({"new": [], "revise": [], "escalate": []}))
    bus = EventBus(asyncio.get_running_loop())
    subscription = bus.subscribe(MaintenanceFinished)

    await skill_passes(
        tmp_path, gateway, [case("K-1")], FakeKv(), bus, settings()
    ).run()

    subscription.close()
    [finished] = [event async for event in subscription]
    assert (finished.role, finished.summary) == (
        "skills",
        "Read 1 tasks, wrote 0 new worker types, revised 0 and escalated 0.",
    )
    assert finished.cost_usd == pytest.approx(0.01)
