import asyncio
from pathlib import Path
from types import SimpleNamespace

from jarvis.app.app_parts import AppParts
from jarvis.app.worker_builder import WorkerBuilder
from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.contracts import TaskRequest, WorkerEvent
from jarvis.cores import CoreNames
from jarvis.memory import MemoryStore
from jarvis.sdk.worker_policy import WorkerPolicy
from tests.fakes import FakeClaudeGateway
from tests.fakes.fake_embedder import FakeEmbedder
from tests.workers.samples import ANSWER, answer_reply, request


async def test_the_pool_runs_the_worker_it_built(config: JarvisConfig, tmp_path: Path):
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
    parts.brain = SimpleNamespace(context=SimpleNamespace(for_task=for_task))
    await parts.memory.open()
    try:
        WorkerBuilder(config).build(parts)
        stream = aiter(parts.bus.subscribe(WorkerEvent))
        await parts.pool.submit(request())
        events = [await asyncio.wait_for(anext(stream), 5.0) for _ in range(3)]
    finally:
        await parts.pool.close()
        await parts.memory.close()
    assert [event.status for event in events] == ["queued", "running", "done"]
    assert events[-1].speech == ANSWER["speech"]
    assert [open_["role"] for open_ in parts.gateway.opens] == ["worker"]
