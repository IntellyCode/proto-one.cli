from jarvis.app.app_parts import AppParts
from jarvis.config import JarvisConfig
from jarvis.workers import WorkerPool
from jarvis.workers.escalation_runner import EscalationRunner
from jarvis.workers.task_worker import TaskWorker


class WorkerBuilder:
    """Builds the hands of a run: the task worker and the worker pool.

    It reads the gateway, the worker policy, the file search, the bus, the prompts, the memory's
    task store and the core names; the worker's task context and deep recall read the brain at
    call time.
    """

    def __init__(self, config: JarvisConfig):
        self._config = config

    def build(self, parts: AppParts):
        """Sets the task worker and the worker pool.

        Args:
            parts: The run's parts, with the parts of `CoreBuilder` set.
        """
        config = self._config
        paths = config.paths
        run_dir = paths.data_dir / "run"
        parts.worker = TaskWorker(
            parts.gateway,
            lambda request: parts.brain.context.for_task(request),
            config.workers,
            paths.wiki_dir,
            policy=parts.policy,
            bus=parts.bus,
            recall=lambda query, since, until, present, turn_text: (
                parts.brain.context.recall_deep(
                    query, since, until, present=present, turn_text=turn_text
                )
            ),
            search=parts.file_search,
        )
        parts.pool = WorkerPool(
            parts.worker,
            EscalationRunner(
                parts.gateway,
                parts.prompts.file("escalation"),
                run_dir / "escalation",
                config.workers.escalation_budget_usd,
            ),
            parts.memory.tasks,
            parts.gateway,
            parts.bus,
            config.workers,
            parts.cores,
            root=paths.wiki_dir,
            default_model=config.claude.roles["worker"],
        )
