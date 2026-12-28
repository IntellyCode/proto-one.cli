import asyncio
import time
from types import SimpleNamespace

from jarvis.app.app_lifecycle import RELOADED_EXPIRY_S, AppLifecycle
from jarvis.app.app_parts import AppParts
from jarvis.app.reload_state import ReloadState
from jarvis.app.shutdown import Shutdown
from jarvis.app.shutdown_trigger import ShutdownTrigger
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import HandoverState, Heard, HeardRun, SpeechProposal, TurnRecord
from jarvis.turns.speaker_runs import SpeakerRuns
from tests.fakes.owner import owner
from tests.memory.samples import turn

VOICE_TURN = turn(
    "T-7", "C-1", 90.0, "Reload.", speaker="user", channel="voice", utterance_id="U-7"
)
HEARD = Heard(
    runs=[
        HeardRun(
            person_id="owner",
            display="Alex",
            band="assumed",
            text="Reload.",
            start_ts=0.0,
            end_ts=2.0,
        )
    ]
)


class FakeTurns:
    """`TurnLog` stand-in holding fixed turns."""

    def __init__(self, *records: TurnRecord):
        self.records = list(records)

    async def get(self, turn_id: str) -> TurnRecord | None:
        """Returns the turn with `turn_id`, or None."""
        return next((record for record in self.records if record.turn_id == turn_id), None)

    async def conversation(self, conversation_id: str) -> list[TurnRecord]:
        """Returns the turns of one conversation."""
        return [record for record in self.records if record.conversation_id == conversation_id]


async def test_close_after_a_failed_start_cancels_the_background_and_runs_every_shutdown_step(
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
    await asyncio.wait_for(AppLifecycle(config, False, parts).close(), 5.0)
    assert parts.tasks[0].cancelled()
    assert closed == ["database"]
    assert [(system, status.status) for system, status in parts.shutdown.systems.items()] == [
        ("background", "closed"),
        ("database", "closed"),
    ]


async def test_wait_returns_zero_after_a_shutdown_request(config: JarvisConfig):
    lifecycle = AppLifecycle(config, False, SimpleNamespace(tasks=[]))
    lifecycle._terminal = asyncio.create_task(asyncio.Event().wait())
    lifecycle._reload_watch = asyncio.create_task(asyncio.Event().wait())
    trigger = ShutdownTrigger(poll_s=0)
    lifecycle._shutdown_watch = asyncio.create_task(trigger.run(lambda: True))
    trigger.request()
    async with asyncio.timeout(1.0):
        assert await lifecycle.wait() == 0


class SavingStore:
    """Holds the reload state the lifecycle saves."""

    def __init__(self):
        self.state: ReloadState | None = None

    def save(self, state: ReloadState):
        """Keeps the saved state."""
        self.state = state


def test_a_reload_saves_the_mind_and_the_requesting_turn(config: JarvisConfig):
    store = SavingStore()
    mind = HandoverState(summary="the slide", lines=["[You] moved the logo"], pending=[])
    parts = SimpleNamespace(
        reload_store=store,
        clock=SimpleNamespace(conversation_id="C-1", started_ts=1.0, last_ts=2.0),
        brain=SimpleNamespace(snapshot=lambda: mind),
        listening=None,
        typed=SimpleNamespace(on=False),
        trigger=SimpleNamespace(requester_turn_id="T-7", by_mind=True),
        memory=SimpleNamespace(turns=SimpleNamespace(off_record_in=lambda conversation_id: False)),
    )
    AppLifecycle(config, False, parts)._save_reload_state(HEARD)
    assert store.state is not None
    assert (store.state.conversation_id, store.state.mind) == ("C-1", mind)
    assert (store.state.requester_turn_id, store.state.requester_heard) == ("T-7", HEARD)
    assert store.state.by_mind is True


def resume_state(**fields) -> ReloadState:
    return ReloadState(
        saved_ts=100.0,
        conversation_id=None,
        started_ts=10.0,
        last_ts=90.0,
        mind=HandoverState(summary=None, lines=[], pending=[]),
        muted=False,
    ).model_copy(update=fields)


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
        controller=ProposingController(),
        brain=SimpleNamespace(
            responder=SimpleNamespace(resumed=[], resume_turn=lambda turn_id: None)
        ),
        memory=SimpleNamespace(turns=FakeTurns(VOICE_TURN)),
        runs=SpeakerRuns(owner()),
    )


async def test_a_resume_after_a_reload_proposes_one_status_line(config: JarvisConfig):
    parts = resuming_parts(resume_state(by_mind=True))
    await AppLifecycle(config, False, parts)._resume()
    [proposal] = parts.controller.proposals
    assert proposal.source == "status"
    assert proposal.injection.kind == "status"
    assert proposal.injection.lines == [
        "[Context]: The reload succeeded. Continue where you stopped."
    ]


async def test_a_keyboard_reload_resumes_in_silence(config: JarvisConfig):
    parts = resuming_parts(resume_state(by_mind=False))
    await AppLifecycle(config, False, parts)._resume()
    assert parts.controller.proposals == []


async def test_a_cold_start_proposes_nothing(config: JarvisConfig):
    parts = resuming_parts(None)
    await AppLifecycle(config, False, parts)._resume()
    assert parts.controller.proposals == []


def resumed_turns(saved_ts: float, requester: str | None) -> list[str]:
    parts = resuming_parts(resume_state(saved_ts=saved_ts, requester_turn_id=requester))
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


async def test_a_resume_seeds_the_runs_of_the_turn_that_asked_for_the_reload():
    resume = resume_state(saved_ts=time.time(), requester_turn_id="T-7", requester_heard=HEARD)
    parts = resuming_parts(resume)
    await AppLifecycle(JarvisConfig.model_construct(), False, parts)._resume()
    assert parts.runs.of("U-7") == HEARD


class ClosingBrain:
    """Records the transcript deletions and the close flag of a brain."""

    def __init__(self):
        self.deleted = 0
        self.closed: list[bool] = []
        self.responder = SimpleNamespace(delete_transcripts=self.delete)
        self.agents = SimpleNamespace(close=self.close_agents)

    def delete(self):
        """Counts a deletion."""
        self.deleted += 1

    async def close_agents(self):
        """Closes the agents."""

    async def close(self, reloading: bool):
        """Records the flag."""
        self.closed.append(reloading)


def closing_parts(brain: ClosingBrain, store: SavingStore) -> SimpleNamespace:
    async def end():
        """Ends the conversation."""

    return SimpleNamespace(
        brain=brain,
        agents=brain.agents,
        reload_store=store,
        clock=SimpleNamespace(conversation_id=None, started_ts=1.0, last_ts=2.0, end=end),
        listening=None,
        typed=SimpleNamespace(on=False),
        trigger=SimpleNamespace(requester_turn_id=None, by_mind=False),
        memory=SimpleNamespace(turns=FakeTurns()),
        runs=SpeakerRuns(owner()),
    )


async def test_a_reload_close_keeps_the_transcripts_and_tells_the_brain_it_reloads(
    config: JarvisConfig,
):
    brain, store = ClosingBrain(), SavingStore()
    brain.snapshot = lambda: HandoverState(summary=None, lines=[], pending=[])
    lifecycle = AppLifecycle(config, False, closing_parts(brain, store))
    lifecycle._reloading = True
    await lifecycle._end_conversation()
    await lifecycle._close_mind()
    assert store.state is not None
    assert (brain.deleted, brain.closed) == (0, [True])


async def test_a_normal_close_deletes_the_transcripts_and_runs_the_reflector(
    config: JarvisConfig,
):
    brain, store = ClosingBrain(), SavingStore()
    lifecycle = AppLifecycle(config, False, closing_parts(brain, store))
    await lifecycle._end_conversation()
    await lifecycle._close_mind()
    assert store.state is None
    assert (brain.deleted, brain.closed) == (1, [False])


def test_a_reload_saves_an_open_off_the_record_span(config: JarvisConfig):
    store = SavingStore()
    mind = HandoverState(summary=None, lines=[], pending=[])
    spans = SimpleNamespace(off_record_in=lambda conversation_id: conversation_id == "C-1")
    parts = SimpleNamespace(
        reload_store=store,
        clock=SimpleNamespace(conversation_id="C-1", started_ts=1.0, last_ts=2.0),
        brain=SimpleNamespace(snapshot=lambda: mind),
        listening=None,
        typed=SimpleNamespace(on=False),
        trigger=SimpleNamespace(requester_turn_id=None, by_mind=False),
        memory=SimpleNamespace(turns=spans),
    )
    AppLifecycle(config, False, parts)._save_reload_state(None)
    assert store.state is not None
    assert store.state.off_record is True


async def test_a_resume_reopens_the_off_the_record_span_of_its_conversation(config: JarvisConfig):
    parts = resuming_parts(resume_state(conversation_id="C-1", off_record=True))
    opened: list[str] = []
    parts.memory.turns.begin_off_record = opened.append
    parts.clock = SimpleNamespace(resume=lambda *args: None)
    parts.ui = SimpleNamespace(show_history=lambda turns: None)
    await AppLifecycle(config, False, parts)._resume()
    assert opened == ["C-1"]
