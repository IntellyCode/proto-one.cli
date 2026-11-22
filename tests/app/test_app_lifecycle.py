import asyncio
import time
from types import SimpleNamespace

from jarvis.app.app_lifecycle import RELOADED_EXPIRY_S, AppLifecycle
from jarvis.app.app_parts import AppParts
from jarvis.app.reload_state import ReloadState
from jarvis.app.shutdown import Shutdown
from jarvis.app.shutdown_trigger import ShutdownTrigger
from jarvis.brain.owner_turn import OwnerTurn
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import HandoverState, Heard, HeardRun, PeopleState, SpeechProposal
from jarvis.cores import CoreNames
from jarvis.turns.speaker_runs import SpeakerRuns
from tests.memory.samples import turn
from tests.reflection.fakes import FakeTurns
from tests.workers.samples import request

VOICE_TURN = turn(
    "T-7", "C-1", 90.0, "Reload.", speaker="user", channel="voice", utterance_id="U-7"
)


def run(person_id: str, display: str) -> HeardRun:
    return HeardRun(
        person_id=person_id,
        display=display,
        band="known",
        text="Reload.",
        start_ts=0.0,
        end_ts=2.0,
        speech_s=2.0,
    )


async def test_close_after_a_failed_start_cancels_the_seed_and_runs_every_shutdown_step(
    config: JarvisConfig,
):
    closed: list[str] = []

    async def close_database():
        closed.append("database")

    parts = AppParts()
    parts.shutdown = Shutdown(EventBus(asyncio.get_running_loop()))
    parts.shutdown.register("database", close_database)
    parts.tasks = [asyncio.create_task(asyncio.Event().wait())]
    parts.dropping = set()
    parts.seeding = asyncio.create_task(asyncio.Event().wait())
    await asyncio.wait_for(AppLifecycle(config, False, parts).close(), 5.0)
    assert parts.seeding.cancelled() and parts.tasks[0].cancelled()
    assert closed == ["database"]
    assert [
        (system, status.status) for system, status in parts.shutdown.systems.items()
    ] == [("background", "closed"), ("database", "closed")]


async def test_wait_returns_zero_after_a_shutdown_request(config: JarvisConfig):
    lifecycle = AppLifecycle(config, False, SimpleNamespace(tasks=[]))
    lifecycle._terminal = asyncio.create_task(asyncio.Event().wait())
    lifecycle._reload_watch = asyncio.create_task(asyncio.Event().wait())
    trigger = ShutdownTrigger(poll_s=0)
    lifecycle._shutdown_watch = asyncio.create_task(trigger.run(lambda: True))
    trigger.request()
    async with asyncio.timeout(1.0):
        assert await lifecycle.wait() == 0


class ReloadPool:
    """A stand-in for the worker pool that reports its tasks and companions."""

    def __init__(self, task_ids: list[str], companions: list[str] | None = None):
        self.task_ids = task_ids
        self.companion_ids = [] if companions is None else companions
        self.ends: list[bool] = []
        self.adopted: list[str] = []

    def running(self) -> list[SimpleNamespace]:
        """Returns one record per task id, carrying the fields of the task request."""
        return [
            SimpleNamespace(task_id=task_id, model_dump=request(task_id).model_dump)
            for task_id in self.task_ids
        ]

    def companions(self) -> list[SimpleNamespace]:
        """Returns one record per companion id."""
        return [SimpleNamespace(task_id=task_id) for task_id in self.companion_ids]

    async def adopt(self, task_id: str):
        """Records the companion brought into the run."""
        self.adopted.append(task_id)

    async def close(self, *, end: bool = True):
        """Records the close and returns with the pool holding no tasks."""
        self.ends.append(end)


class SnapshottingWorker:
    """A stand-in for the task worker whose snapshot names the task."""

    def __init__(self):
        self.snapshots: list[str] = []

    def snapshot(self, task_id: str) -> HandoverState:
        """Records the task and returns a state naming it."""
        self.snapshots.append(task_id)
        return HandoverState(summary=f"{task_id} so far", lines=[], pending=[])


class SavingStore:
    """Holds the reload state the lifecycle saves."""

    def __init__(self):
        self.state: ReloadState | None = None

    def save(self, state: ReloadState):
        """Keeps the saved state."""
        self.state = state


async def test_a_second_reload_carries_only_the_numbers_of_the_tasks_it_resubmits(
    config: JarvisConfig,
):
    cores = CoreNames()
    for task_id in ("K-1", "K-2"):
        cores.assign(task_id)
    lifecycle = AppLifecycle(
        config,
        False,
        SimpleNamespace(
            pool=ReloadPool(["K-1"]), cores=cores, worker=SnapshottingWorker()
        ),
    )
    lifecycle._reloading = True
    await lifecycle._close_workers()
    assert lifecycle._task_cores == {"K-1": 1}
    lifecycle._parts = SimpleNamespace(
        pool=ReloadPool(["K-2"]), cores=cores, worker=SnapshottingWorker()
    )
    await lifecycle._close_workers()
    assert lifecycle._task_cores == {"K-2": 2}


def resume_state(companions: dict[str, HandoverState]) -> ReloadState:
    return ReloadState(
        saved_ts=100.0,
        conversation_id="C-1",
        started_ts=10.0,
        last_ts=90.0,
        mind=HandoverState(summary=None, lines=[], pending=[]),
        reflection=HandoverState(summary=None, lines=[], pending=[]),
        muted=False,
        people=PeopleState(tracks=[], current=None, guests={}, present=[]),
        tasks=[request("K-1")],
        cores={},
        companions=companions,
    )


async def test_a_reload_keeps_the_rolling_state_of_every_companion(config: JarvisConfig):
    cores = CoreNames()
    cores.assign("K-2")
    pool = ReloadPool(["K-1"], companions=["K-2", "K-3"])
    lifecycle = AppLifecycle(
        config,
        False,
        SimpleNamespace(pool=pool, cores=cores, worker=SnapshottingWorker()),
    )
    lifecycle._reloading = True
    await lifecycle._close_workers()
    assert lifecycle._companions == {
        "K-2": HandoverState(summary="K-2 so far", lines=[], pending=[]),
        "K-3": HandoverState(summary="K-3 so far", lines=[], pending=[]),
    }
    assert lifecycle._task_cores == {"K-2": 1}
    assert pool.ends == [False]


def test_a_reload_saves_the_companion_states(config: JarvisConfig):
    store = SavingStore()
    state = HandoverState(summary="the slide", lines=["[You] moved the logo"], pending=[])
    parts = SimpleNamespace(
        reload_store=store,
        clock=SimpleNamespace(conversation_id="C-1", started_ts=1.0, last_ts=2.0),
        brain=SimpleNamespace(snapshot=lambda: HandoverState(summary=None, lines=[], pending=[])),
        reflector=SimpleNamespace(
            snapshot=lambda: HandoverState(summary=None, lines=[], pending=[])
        ),
        listening=None,
        people=SimpleNamespace(
            snapshot=lambda: PeopleState(tracks=[], current=None, guests={}, present=[])
        ),
        typed=SimpleNamespace(on=False),
        trigger=SimpleNamespace(requester_turn_id="T-7", by_mind=True),
    )
    lifecycle = AppLifecycle(config, False, parts)
    lifecycle._companions = {"K-2": state}
    lifecycle._save_reload_state(None)
    assert store.state is not None
    assert store.state.companions == {"K-2": state}
    assert store.state.requester_turn_id == "T-7"
    assert store.state.by_mind is True


async def test_a_resume_restores_the_companions_and_adopts_the_one_left_out(
    config: JarvisConfig,
):
    restored: list[tuple[str, HandoverState]] = []
    pool = ReloadPool([])
    parts = SimpleNamespace(
        pool=pool,
        worker=SimpleNamespace(
            restore=lambda task_id, state: restored.append((task_id, state))
        ),
    )
    kept = HandoverState(summary="K-1 so far", lines=[], pending=[])
    waited = HandoverState(summary="K-2 so far", lines=[], pending=["catch up"])
    resume = resume_state({"K-1": kept, "K-2": waited})
    lifecycle = AppLifecycle(config, False, parts)
    lifecycle._restore_companions(resume)
    await lifecycle._adopt_companions(resume)
    assert restored == [("K-1", kept), ("K-2", waited)]
    assert pool.adopted == ["K-2"]


async def test_a_shutdown_ends_every_companion(config: JarvisConfig):
    pool = ReloadPool([])
    lifecycle = AppLifecycle(
        config,
        False,
        SimpleNamespace(pool=pool, cores=CoreNames(), worker=SnapshottingWorker()),
    )
    await lifecycle._close_workers()
    assert pool.ends == [True]


class ProposingController:
    """A stand-in for the turn controller that keeps every speech proposal."""

    def __init__(self):
        self.proposals: list[SpeechProposal] = []

    async def propose_speech(self, proposal: SpeechProposal) -> str:
        """Keeps the proposal and accepts it."""
        self.proposals.append(proposal)
        return "accepted"


def resuming_parts(resume: ReloadState | None) -> SimpleNamespace:
    return SimpleNamespace(
        resume=resume,
        listening=None,
        typed=SimpleNamespace(on=False),
        pool=SimpleNamespace(submit=lambda request: asyncio.sleep(0)),
        worker=SimpleNamespace(restore=lambda task_id, state: None),
        controller=ProposingController(),
        brain=SimpleNamespace(
            responder=SimpleNamespace(resumed=[], resume_turn=lambda turn_id: None)
        ),
        memory=SimpleNamespace(turns=FakeTurns(VOICE_TURN)),
        runs=SpeakerRuns(SimpleNamespace(), SimpleNamespace()),
    )


async def test_a_resume_after_a_reload_proposes_one_status_line(config: JarvisConfig):
    resume = resume_state({}).model_copy(
        update={"conversation_id": None, "tasks": [], "by_mind": True}
    )
    parts = resuming_parts(resume)
    await AppLifecycle(config, False, parts)._resume()
    [proposal] = parts.controller.proposals
    assert proposal.source == "status"
    assert proposal.injection.kind == "status"
    assert proposal.injection.lines == [
        "[Context]: The reload succeeded. Continue where you stopped."
    ]


async def test_a_keyboard_reload_resumes_in_silence(config: JarvisConfig):
    resume = resume_state({}).model_copy(
        update={"conversation_id": None, "tasks": [], "by_mind": False}
    )
    parts = resuming_parts(resume)
    await AppLifecycle(config, False, parts)._resume()
    assert parts.controller.proposals == []


async def test_a_cold_start_proposes_nothing(config: JarvisConfig):
    parts = resuming_parts(None)
    await AppLifecycle(config, False, parts)._resume()
    assert parts.controller.proposals == []


def resumed_turns(saved_ts: float, requester: str | None) -> list[str]:
    resume = resume_state({}).model_copy(
        update={
            "conversation_id": None,
            "tasks": [],
            "saved_ts": saved_ts,
            "requester_turn_id": requester,
        }
    )
    parts = resuming_parts(resume)
    turns: list[str] = []
    parts.brain.responder.resume_turn = turns.append
    asyncio.run(AppLifecycle(JarvisConfig.model_construct(), False, parts)._resume())
    return turns


def test_a_resume_gives_the_status_turn_the_requesting_turn():
    assert resumed_turns(time.time(), "T-7") == ["T-7"]


def test_a_resume_without_a_requesting_turn_gives_none():
    assert resumed_turns(time.time(), None) == []


def test_a_resume_past_the_expiry_gives_none():
    assert resumed_turns(time.time() - RELOADED_EXPIRY_S - 1, "T-7") == []


async def refusal_after_resume(person_id: str, display: str) -> str | None:
    resume = resume_state({}).model_copy(
        update={
            "conversation_id": None,
            "tasks": [],
            "saved_ts": time.time(),
            "requester_turn_id": "T-7",
            "requester_heard": Heard(runs=[run(person_id, display)]),
        }
    )
    parts = resuming_parts(resume)
    await AppLifecycle(JarvisConfig.model_construct(), False, parts)._resume()
    return await OwnerTurn(parts.memory.turns, parts.runs).refusal("T-7")


async def test_a_voice_turn_of_the_owner_that_asked_for_the_reload_stays_his_after_the_resume():
    assert await refusal_after_resume("owner", "Alex") is None


async def test_a_voice_turn_of_a_guest_that_asked_for_the_reload_stays_refused_after_resume():
    assert await refusal_after_resume("guest-1", "Guest 1") is not None
