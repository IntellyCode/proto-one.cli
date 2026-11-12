import pytest

from jarvis.brain import Brain
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import HandoverState
from jarvis.memory import MemoryStore
from tests.brain.fakes import FakeLexicon, FakeTasks
from tests.fakes import FakeClaudeGateway
from tests.fakes.owner import owner


async def test_close_closes_the_responder_session(
    config: JarvisConfig,
    gateway: FakeClaudeGateway,
    memory: MemoryStore,
    tasks: FakeTasks,
    bus: EventBus,
):
    gateway.script("responder")
    brain = Brain(config, gateway, memory, tasks, None, None, bus, owner())
    assert await brain.start() == "ready"
    await brain.close()
    assert gateway.sessions[0].closed
    assert [options["role"] for options in gateway.opens] == ["responder"]


@pytest.mark.parametrize(
    ("lexicon", "names"),
    [
        (None, ["start_task", "task_status", "cancel_task", "recall_deep", "remember"]),
        (
            FakeLexicon(),
            [
                "start_task",
                "task_status",
                "cancel_task",
                "recall_deep",
                "remember",
                "lexicon_correct",
            ],
        ),
    ],
)
async def test_the_shared_lexicon_brings_lexicon_correct_and_the_terms_line(
    config, gateway, memory, tasks, bus, lexicon, names
):
    brain = Brain(config, gateway, memory, tasks, None, None, bus, owner(), lexicon=lexicon)
    assert brain.tools.names == names
    prompt = await brain.context.session_prompt("responder-1", None, [])
    terms = "Names and terms Denis uses: Knightian, Ellsberg"
    assert (terms in prompt.path.read_text()) is (lexicon is not None)


async def test_the_snapshot_is_the_responders_history(config, gateway, memory, tasks, bus):
    brain = Brain(config, gateway, memory, tasks, None, None, bus, owner())
    state = HandoverState(summary="Earlier.", lines=["[Person: Denis]: Hi."], pending=[])
    brain.restore(state, "C-1")
    assert brain.snapshot() == state
    assert brain.responder.origin == ("C-1", None)
