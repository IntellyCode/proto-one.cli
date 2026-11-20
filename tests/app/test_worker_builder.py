import asyncio
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from claude_agent_sdk import tool

from jarvis.app.app_parts import AppParts
from jarvis.app.owner_ask import OwnerAsk
from jarvis.app.preflight import Preflight
from jarvis.app.task_presence import TaskPresence
from jarvis.app.worker_builder import WorkerBuilder
from jarvis.brain.approval_gate import CURRENT, ApprovalGate
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import TaskRequest, WorkerEvent
from jarvis.cores import CoreNames
from jarvis.mac import Mac
from jarvis.memory import MemoryStore
from jarvis.sdk.worker_policy import WorkerPolicy
from jarvis.show import Show
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder
from tests.workers.samples import ANSWER, answer_reply, request


class RecordingShutdown:
    """Records the close steps the builder registers."""

    def __init__(self):
        self.steps: list[tuple[str, Any]] = []

    def register(self, system: str, step):
        """Records one close step."""
        self.steps.append((system, step))


async def _parts(config: JarvisConfig, tmp_path: Path, resume: Any = None) -> AppParts:
    """Returns parts after `WorkerBuilder.build`, with the brain's task context faked."""
    prompt = tmp_path / "worker.md"
    prompt.write_text("Worker prompt.")

    async def for_task(task: TaskRequest) -> SimpleNamespace:
        return SimpleNamespace(
            system_prompt_path=prompt, prompt=f"Question: {task.question}", injected_ids=[]
        )

    parts = AppParts()
    parts.gateway = FakeClaudeGateway()
    parts.gateway.script("worker", answer_reply())
    parts.bus = EventBus(asyncio.get_running_loop())
    parts.policy = WorkerPolicy(config.access, config.workers, config.paths, tmp_path)
    parts.file_search = None
    parts.prompts = SimpleNamespace(file=lambda name: tmp_path / f"{name}.md")
    parts.memory = MemoryStore(config, parts.bus, FakeEmbedder())
    parts.cores = CoreNames()
    parts.owner = SimpleNamespace(label="the owner")
    parts.runs = SimpleNamespace(of=lambda utterance_id: None)
    parts.time_sense = SimpleNamespace(
        parse=lambda text: datetime.fromisoformat(text).timestamp(),
        local=datetime.fromtimestamp,
    )
    parts.brain = SimpleNamespace(context=SimpleNamespace(for_task=for_task))
    parts.resume = resume
    parts.shutdown = RecordingShutdown()
    await parts.memory.open()
    WorkerBuilder(config).build(parts)
    return parts


async def test_the_pool_runs_the_worker_it_built(config: JarvisConfig, tmp_path: Path):
    parts = await _parts(config, tmp_path)
    try:
        stream = aiter(parts.bus.subscribe(WorkerEvent))
        await parts.pool.submit(request())
        events = [await asyncio.wait_for(anext(stream), 5.0) for _ in range(3)]
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert [event.status for event in events] == ["queued", "running", "done"]
    assert events[-1].speech == ANSWER["speech"]
    assert [open_["role"] for open_ in parts.gateway.opens] == ["worker"]


async def test_the_pool_logs_every_message_to_the_memory_store(
    config: JarvisConfig, tmp_path: Path
):
    parts = await _parts(config, tmp_path)
    try:
        assert parts.pool._messages is parts.memory.task_messages
    finally:
        await parts.pool.close()
        await parts.memory.close()


async def test_the_mac_part_and_the_gate_arrive_with_the_worker(
    config: JarvisConfig, tmp_path: Path
):
    parts = await _parts(config, tmp_path)
    try:
        assert isinstance(parts.mac, Mac)
        assert isinstance(parts.gate, ApprovalGate)
        assert parts.worker._chrome is None
    finally:
        await parts.pool.close()
        await parts.memory.close()


async def test_the_gate_reports_through_the_pool(config: JarvisConfig, tmp_path: Path):
    parts = await _parts(config, tmp_path)
    recorded: list[tuple[str, str]] = []

    async def message(task_id: str, text: str) -> str:
        recorded.append((task_id, text))
        return "Recorded."

    try:
        parts.pool.message = message
        reply = await parts.gate._report("K-1", "x")
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert recorded == [("K-1", "x")]
    assert reply == "Recorded."


async def test_the_gate_asks_through_the_worker(config: JarvisConfig, tmp_path: Path):
    parts = await _parts(config, tmp_path)
    recorded: list[tuple[str, str | None, str, str, str]] = []

    async def ask_lead(
        task_id: str, core: str | None, text: str, question_id: str, action_id: str
    ) -> str:
        recorded.append((task_id, core, text, question_id, action_id))
        return "Asked."

    try:
        parts.worker.ask_lead = ask_lead
        reply = await parts.gate._ask("K-1", "Core 1", "text", "Q-1", "A-1")
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert recorded == [("K-1", "Core 1", "text", "Q-1", "A-1")]
    assert reply == "Asked."


async def test_the_gate_resolves_through_the_worker_questions(
    config: JarvisConfig, tmp_path: Path
):
    parts = await _parts(config, tmp_path)
    recorded: list[tuple[str, str]] = []

    def resolve(task_id: str, question_id: str) -> bool:
        recorded.append((task_id, question_id))
        return True

    try:
        parts.worker.questions.resolve = resolve
        assert parts.gate._resolve("K-1", "Q-1") is True
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert recorded == [("K-1", "Q-1")]


async def test_the_worker_binds_mac_tools_per_task(config: JarvisConfig, tmp_path: Path):
    playing = config.model_copy(
        update={"automation": config.automation.model_copy(update={"music": True})}
    )
    parts = await _parts(playing, tmp_path)
    try:
        bound = [definition.name for definition in parts.worker._mac_tools("K-1", "Core 1")]
        names = [definition.name for definition in parts.mac.tools.worker_tools()]
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert bound == names


async def test_the_worker_binds_screen_tools_per_task(
    config: JarvisConfig, tmp_path: Path, monkeypatch
):
    screen_on = config.model_copy(
        update={"automation": config.automation.model_copy(update={"screen": True})}
    )

    async def handler(args: dict) -> dict:
        return {"content": []}

    class Recorder:
        """A `Mac` stand-in whose tools hold the screen tool."""

        def __init__(self, *args, **kwargs):
            self.chrome = None
            self.tools = SimpleNamespace(
                worker_tools=lambda: [],
                screen_tools=lambda: [
                    tool("look_at_screen", "Looks.", {"type": "object"})(handler)
                ],
                screen_view=None,
            )

    monkeypatch.setattr("jarvis.app.worker_builder.Mac", Recorder)
    parts = await _parts(screen_on, tmp_path)
    try:
        names = [
            definition.name for definition in parts.worker._screen_tools("K-1", "Core 1")
        ]
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert names == ["look_at_screen"]


async def test_the_worker_carries_the_chrome_ready_callable(config: JarvisConfig, tmp_path: Path):
    browsing = config.model_copy(
        update={"automation": config.automation.model_copy(update={"chrome": True})}
    )
    parts = await _parts(browsing, tmp_path)
    try:
        assert parts.worker._chrome == parts.mac.chrome.ready
    finally:
        await parts.pool.close()
        await parts.memory.close()


async def test_the_screen_view_runs_as_its_task_outside_a_tool_call(
    config: JarvisConfig, tmp_path: Path, monkeypatch
):
    recorded: dict[str, Any] = {}

    class Recorder:
        """A `Mac` stand-in whose screen view asks the task absence, as `ScreenTools.view` does."""

        def __init__(self, *args, **kwargs):
            self.chrome = None

            async def screen_view() -> list[dict]:
                recorded["absence"] = await kwargs["absence"]()
                return []

            self.tools = SimpleNamespace(
                worker_tools=lambda: [], screen_tools=lambda: [], screen_view=screen_view
            )

    monkeypatch.setattr("jarvis.app.worker_builder.Mac", Recorder)
    parts = await _parts(config, tmp_path)
    try:
        assert await parts.worker._screen_view("K-unknown", "Core 1") == []
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert recorded["absence"] != ""


async def test_the_mac_part_receives_the_task_absence(
    config: JarvisConfig, tmp_path: Path, monkeypatch
):
    recorded: dict[str, Any] = {}

    class Recorder:
        """A `Mac` stand-in that records its arguments."""

        def __init__(self, *args, **kwargs):
            recorded["args"] = args
            recorded["kwargs"] = kwargs
            self.chrome = None
            self.tools = SimpleNamespace(
                worker_tools=lambda: [], screen_tools=lambda: [], screen_view=None
            )

    monkeypatch.setattr("jarvis.app.worker_builder.Mac", Recorder)
    parts = await _parts(config, tmp_path)
    try:
        absence = recorded["kwargs"]["absence"]
        assert absence.__name__ == "absence"
        assert isinstance(absence.__self__, TaskPresence)
    finally:
        await parts.pool.close()
        await parts.memory.close()


async def test_the_mail_attachment_check_refuses_a_path_of_a_task_without_rules(
    config: JarvisConfig, tmp_path: Path, monkeypatch
):
    recorded: dict[str, Any] = {}

    class Recorder:
        """A `Mac` stand-in that records its arguments."""

        def __init__(self, *args, **kwargs):
            recorded["kwargs"] = kwargs
            self.chrome = None
            self.tools = SimpleNamespace(
                worker_tools=lambda: [], screen_tools=lambda: [], screen_view=None
            )

    monkeypatch.setattr("jarvis.app.worker_builder.Mac", Recorder)
    parts = await _parts(config, tmp_path)
    try:
        token = CURRENT.set(("K-404", None))
        try:
            reason = await recorded["kwargs"]["readable"]("/x/y.pdf")
        finally:
            CURRENT.reset(token)
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert reason == "/x/y.pdf lies outside the read rules of the task"


async def test_the_show_reaches_the_worker_the_pool_and_the_shutdown(
    config: JarvisConfig, tmp_path: Path
):
    parts = await _parts(config, tmp_path)
    try:
        assert isinstance(parts.show, Show)
        assert isinstance(parts.show._asks.__self__, OwnerAsk)
        ended: list[tuple[str, str]] = []

        async def show_end(task_id: str):
            ended.append(("show", task_id))

        async def mac_end(task_id: str):
            ended.append(("mac", task_id))

        parts.show.end = show_end
        parts.mac.end = mac_end
        await parts.pool._on_end("K-1")
        assert ended == [("show", "K-1"), ("mac", "K-1")]
        assert parts.pool._on_stop == parts.gate.end_task
        assert parts.pool._on_relaunch == parts.gate.end_task
        assert parts.pool._showing == parts.show.showing
        assert parts.shutdown.steps == [("workers", parts.show.close)]
    finally:
        await parts.pool.close()
        await parts.memory.close()


async def test_an_idle_close_keeps_the_staged_action_and_a_cancel_drops_it(
    config: JarvisConfig, tmp_path: Path
):
    parts = await _parts(config, tmp_path)

    async def run():
        return "sent"

    try:
        CURRENT.set(("K-1", None))
        parts.gate.stage("Send to Anna.", run)
        await asyncio.sleep(0)
        await parts.pool._on_end("K-1")
        assert len(parts.gate._staged) == 1
        parts.pool._on_stop("K-1")
        assert parts.gate._staged == {}
    finally:
        await parts.pool.close()
        await parts.memory.close()


async def test_the_show_keeps_the_folders_of_the_resumed_tasks(
    config: JarvisConfig, tmp_path: Path
):
    show_dir = config.paths.data_dir / "show"
    (show_dir / "K-9").mkdir(parents=True)
    (show_dir / "K-8").mkdir()
    resume = SimpleNamespace(tasks=[SimpleNamespace(task_id="K-9")], companions={})
    parts = await _parts(config, tmp_path, resume)
    try:
        assert (show_dir / "K-9").is_dir()
        assert not (show_dir / "K-8").exists()
    finally:
        await parts.pool.close()
        await parts.memory.close()


async def test_without_a_skills_folder_the_worker_loads_no_plugin(
    config: JarvisConfig, tmp_path: Path
):
    parts = await _parts(config, tmp_path)
    try:
        assert parts.worker._plugins() == []
    finally:
        await parts.pool.close()
        await parts.memory.close()


async def test_an_owner_plugin_dir_gives_the_worker_that_plugin_and_writes_nothing_under_data(
    config: JarvisConfig, tmp_path: Path
):
    plugin = tmp_path / "plugins"
    (plugin / "skills").mkdir(parents=True)
    skills = config.skills.model_copy(update={"owner_plugin_dir": plugin})
    parts = await _parts(config.model_copy(update={"skills": skills}), tmp_path)
    try:
        assert parts.worker._plugins() == [plugin]
        assert sorted(path.name for path in plugin.iterdir()) == ["skills"]
        assert Preflight().check_writes(config) == []
    finally:
        await parts.pool.close()
        await parts.memory.close()


async def test_the_worker_loads_the_learned_root_and_the_owner_root_when_both_exist(
    config: JarvisConfig, tmp_path: Path
):
    plugin = tmp_path / "plugins"
    (plugin / "skills").mkdir(parents=True)
    skills = config.skills.model_copy(update={"owner_plugin_dir": plugin})
    changed = config.model_copy(update={"skills": skills})
    parts = await _parts(changed, tmp_path)
    try:
        learned = changed.paths.data_dir / "skills"
        learned.mkdir(parents=True, exist_ok=True)
        assert parts.worker._plugins() == [learned, plugin]
    finally:
        await parts.pool.close()
        await parts.memory.close()
