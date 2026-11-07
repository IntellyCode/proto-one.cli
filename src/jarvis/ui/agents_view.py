from rich.console import Group, RenderableType
from rich.text import Text

from jarvis.ui.brain_state import BrainState
from jarvis.ui.palette import BRASS, INK, INK_DIM
from jarvis.ui.plate_view import PlateView

COLUMNS = ["agent", "model", "now", "doing", "usd"]
LIVE = ("responder", "bridge", "worker")


class AgentsView(PlateView):
    """The agents page.

    One row per agent with its model, state, work and session cost, then the latest worker task
    with its detail and sources.
    """

    def draw(self, state: BrainState) -> RenderableType:
        """Returns the agents page drawn from `state`."""
        parts: list[RenderableType] = [
            self.heading("Agents", "view only · this session"),
            Text(),
            self.table(COLUMNS, agent_rows(state), accent=2, color=BRASS),
        ]
        task = latest_task(state)
        if task:
            parts += [Text(), self.heading(task[0], task[1])]
            parts += [
                Text(line, style=INK if k == 0 else INK_DIM) for k, line in enumerate(task[2:])
            ]
        return Group(*parts)


def agent_rows(state: BrainState) -> list[tuple[str, str, str, str, str]]:
    """Returns the agent rows.

    The responder and the bridge come first, then every worker task, then every other role that
    ran or reported this session.
    """
    cost: dict[str, float] = {}
    model: dict[str, str] = {}
    for run in state.runs:
        cost[run.role] = cost.get(run.role, 0.0) + (run.cost_usd or 0.0)
        model[run.role] = run.model
    composing = state.turn_state in ("user_thinking", "answer_speaking")
    rows = [
        ("responder", model.get("responder", "—"), "composing" if composing else "ready",
         f"turn {state.turns}", f"{cost.get('responder', 0.0):.3f}"),
        ("bridge", model.get("bridge", "—"),
         "speaking" if state.turn_state == "bridge_speaking" else "ready",
         state.bridge_text or "—", f"{cost.get('bridge', 0.0):.3f}"),
    ]
    for worker in state.workers.values():
        rows.append((f"worker {worker.task_id}", f"{model.get('worker', '—')} {worker.effort}",
                     worker.status, worker.summary, f"{worker.cost_usd or 0.0:.3f}"))
    passes = {event.role: event for event in state.passes}
    roles = sorted((set(cost) | set(passes)) - set(LIVE))
    for role in roles:
        now, doing = "—", "—"
        if role in passes:
            now, doing = f"last {PlateView.clock(passes[role].ts)}", passes[role].summary
        if role == "heartbeat" and state.beats:
            beat = state.beats[-1]
            now, doing = f"last {PlateView.clock(beat.ts)}", f"{beat.outcome} {beat.page or ''}"
        rows.append((role, model.get(role, "—"), now, doing, f"{cost.get(role, 0.0):.3f}"))
    return rows


def latest_task(state: BrainState) -> list[str]:
    """Returns the latest worker task as a heading, a note and its lines, or an empty list."""
    if not state.workers:
        return []
    worker = max(state.workers.values(), key=lambda event: event.ts)
    lines = [worker.summary]
    if worker.error:
        lines.append(f"error: {worker.error}")
    if worker.speech:
        lines.append(f"speech: {worker.speech}")
    if worker.detail:
        lines.append(worker.detail)
    lines += [f"source: {source}" for source in worker.sources]
    return [worker.task_id, f"{worker.kind} · {worker.effort} · {worker.status}", *lines]
