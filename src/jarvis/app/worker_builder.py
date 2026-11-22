from jarvis.app.app_parts import AppParts
from jarvis.app.owner_ask import OwnerAsk
from jarvis.app.task_presence import TaskPresence
from jarvis.brain.approval_gate import CURRENT, ApprovalGate
from jarvis.brain.conversation_summarizer import ConversationSummarizer
from jarvis.brain.owner_turn import OwnerTurn
from jarvis.config import JarvisConfig
from jarvis.mac import Mac
from jarvis.show import Show
from jarvis.skills.skills import Skills
from jarvis.workers import WorkerPool
from jarvis.workers.escalation_runner import EscalationRunner
from jarvis.workers.task_worker import TaskWorker


class WorkerBuilder:
    """Builds the hands of a run: the Mac part, the gate, the show, the worker and the pool.

    It reads the gateway, the worker policy, the file search, the bus, the prompts, the memory's
    task store and turn log, the core names, the owner's label, the speaker runs, the time sense,
    the shutdown steps and the resumed tasks; the worker's task context and deep recall read the
    brain at call time.
    """

    def __init__(self, config: JarvisConfig):
        self._config = config

    def build(self, parts: AppParts):
        """Sets the Mac part, the approval gate, the show, the task worker and the worker pool.

        The gate reports each approved action's outcome to its task through the pool, and puts
        each staged action's approval question to System 1 through the task worker and removes
        it when the action ends. A cancelled or failed task's staged actions leave the gate; an
        idle close keeps them. The gate puts one staged action at a time to System 1.

        It builds `Skills` on the learned plugin root `data/skills` and, with
        `skills.owner_plugin_dir` set, the owner's plugin root, and the task worker opens every
        session with the plugin roots that exist.

        Args:
            parts: The run's parts, with the parts of `CoreBuilder` set.
        """
        config = self._config
        paths = config.paths
        run_dir = paths.data_dir / "run"
        owner_turn = OwnerTurn(parts.memory.turns, parts.runs)
        parts.gate = ApprovalGate(
            parts.memory.turns,
            owner_turn,
            parts.owner.label,
            config.automation.approval_s,
            config.automation.confirm,
            report=lambda task_id, text: parts.pool.message(task_id, text),
            ask=lambda task_id, core, text, question_id, action_id: parts.worker.ask_lead(
                task_id, core, text, question_id, action_id
            ),
            resolve=lambda task_id, question_id: parts.worker.questions.resolve(
                task_id, question_id
            ),
        )

        async def readable(path: str) -> str | None:
            task_id, _ = CURRENT.get()
            check = parts.worker.read_check(task_id)
            if check is None:
                return f"{path} lies outside the read rules of the task"
            return await check.reason(path)

        async def writable(path: str) -> str | None:
            task_id, _ = CURRENT.get()
            check = parts.worker.read_check(task_id)
            if check is None:
                return f"{path} lies outside the write folders of the task"
            return await check.write_reason(path)

        parts.mac = Mac(
            config.automation,
            parts.owner.label,
            parts.time_sense.parse,
            parts.time_sense.local,
            parts.gate.stage,
            queue_name=f"{config.listen.name} queue",
            queue_file=paths.data_dir / "music_queue.json",
            absence=TaskPresence(
                owner_turn,
                parts.memory.tasks,
                lambda: parts.clock.conversation_id,
                config.automation.screen_presence_s,
            ).absence,
            readable=readable,
            writable=writable,
            task=lambda: CURRENT.get()[0],
        )
        parts.show = Show(
            config.show,
            paths.data_dir,
            parts.owner,
            lambda task_id, text: parts.pool.note(task_id, text),
            lambda task_id: parts.pool.touch(task_id),
            parts.time_sense.local,
            OwnerAsk(
                parts.memory.turns,
                owner_turn,
                parts.memory.tasks,
                lambda: parts.clock.conversation_id,
            ).holds,
        )
        keep: set[str] = set()
        if parts.resume is not None:
            keep = {request.task_id for request in parts.resume.tasks} | set(
                parts.resume.companions
            )
        parts.show.sweep(keep)
        parts.skills = Skills(
            paths.data_dir / "skills",
            config.skills.owner_plugin_dir,
            parts.owner,
            config.listen.name,
            config.skills.menu_max,
            parts.memory.tasks.type_uses,
        )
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
            chrome=None if parts.mac.chrome is None else parts.mac.chrome.ready,
            mac_tools=lambda task_id, core: parts.gate.bind(
                task_id, core, parts.mac.tools.worker_tools()
            ),
            screen_tools=lambda task_id, core: parts.gate.bind(
                task_id, core, parts.mac.tools.screen_tools()
            ),
            screen_view=lambda task_id, core: parts.gate.call_as(
                task_id, core, parts.mac.tools.screen_view
            ),
            show_tools=parts.show.worker_tools,
            summarise=ConversationSummarizer(
                parts.gateway, parts.prompts, config.responder.summary_budget_usd
            ).summarize,
            plugins=parts.skills.plugins,
        )
        async def end(task_id: str):
            await parts.show.end(task_id)
            await parts.mac.end(task_id)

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
            messages=parts.memory.task_messages,
            default_model=config.claude.roles["worker"],
            on_end=end,
            on_stop=parts.gate.end_task,
            on_relaunch=parts.gate.end_task,
            showing=parts.show.showing,
        )
        parts.shutdown.register("workers", parts.show.close)
