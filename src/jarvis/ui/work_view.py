from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from jarvis.ui.brain_state import BrainState
from jarvis.ui.palette import BRASS, INK, INK_DIM
from jarvis.ui.plate_view import PlateView
from jarvis.ui.status_line import phase

LABEL_WIDTH = 14
SECTION_ROWS = 6
COLUMNS = ["agent", "model", "now", "doing", "last run"]
ROLE_NAMES = {
    "sleep_agent": "sleep",
    "sleep_light": "light sleep · lexicon",
    "personality": "character",
}
LISTED = ("heartbeat", "sleep_agent", "sleep_light", "lessons", "personality", "verifier",
          "escalation")
LIVE = ("responder", "reflect", "worker")


class WorkView(PlateView):
    """The work page: what each agent is doing, in plain lines.

    Six sections: the agents (a table of the mind, the reflection, each worker task and every other
    role that runs, each with its model, state, work and last run), the latest task with its
    detail and sources, the heartbeat ticks, the maintenance passes, the memory recalled for
    the last turn and the last trace. The lists show their latest `SECTION_ROWS` rows, and the
    trace shows its claim and every line. A cell or line longer than its column wraps onto
    further lines.
    """

    def draw(self, state: BrainState) -> RenderableType:
        """Returns the work page drawn from `state`."""
        parts: list[RenderableType] = [
            self.heading("Agents"),
            self.table(COLUMNS, agent_rows(state), accent=2, color=BRASS),
            Text(),
        ]
        for title, rows in (
            ("Latest task", task_rows(state)),
            ("Heartbeat", tick_rows(state)),
            ("Maintenance", pass_rows(state)),
            ("Recalled memory", recalled_rows(state)),
            ("Trace", trace_rows(state)),
        ):
            parts += [self.heading(title), lines(rows or [("", "nothing yet")]), Text()]
        return Group(*parts)


def lines(rows: list[tuple[str, str]]) -> Table:
    """Returns `rows` as a label column and a text column that wraps."""
    grid = Table.grid(expand=True, padding=(0, 2, 0, 0))
    grid.add_column(width=LABEL_WIDTH, overflow="fold", style=BRASS)
    grid.add_column(ratio=1, overflow="fold", style=INK)
    for label, text in rows:
        grid.add_row(Text(label, style=BRASS), Text(text, style=INK if label else INK_DIM))
    return grid


def agent_rows(state: BrainState) -> list[tuple[str, str, str, str, str]]:
    """Returns the agent rows: mind, reflection, each worker task, then every other role.

    A role appears when it is in `LISTED`, ran this session or finished a pass.
    """
    model: dict[str, str] = {}
    last: dict[str, str] = {}
    cost: dict[str, float] = {}
    for run in state.runs:
        model[run.role] = run.model
        cost[run.role] = cost.get(run.role, 0.0) + (run.cost_usd or 0.0)
        outcome = "error" if run.is_error else "done"
        last[run.role] = f"{PlateView.clock(run.finished_ts)} · {outcome} · ${cost[run.role]:.3f}"
    word = phase(state.turn_state, state.playing, state.systems)
    mind = "speaking" if state.playing else "composing" if word == "THINKING" else "ready"
    rows = [
        ("mind", model.get("responder", "—"), mind, f"turn {state.turns}",
         last.get("responder", "—")),
        ("reflection", model.get("reflect", "—"), "ready", "—", last.get("reflect", "—")),
    ]
    for worker in sorted(state.workers.values(), key=lambda event: event.ts)[-SECTION_ROWS:]:
        rows.append((str(worker.core), f"{model.get('worker', '—')} {worker.effort}",
                     worker.status, worker.summary, last.get("worker", "—")))
    passes = {event.role: event for event in state.passes}
    for role in [*LISTED, *sorted((set(model) | set(passes)) - set(LISTED) - set(LIVE))]:
        now, doing = "idle", "—"
        if role in passes:
            now, doing = f"pass {PlateView.clock(passes[role].ts)}", passes[role].summary
        if role == "heartbeat" and state.beats:
            beat = state.beats[-1]
            now = f"tick {PlateView.clock(beat.ts)}"
            doing = " ".join(filter(None, [beat.outcome, beat.page]))
        rows.append((ROLE_NAMES.get(role, role), model.get(role, "—"), now, doing,
                     last.get(role, "—")))
    return rows


def task_rows(state: BrainState) -> list[tuple[str, str]]:
    """Returns the latest task's status line, error, speech, detail and sources."""
    if not state.workers:
        return []
    latest = max(state.workers.values(), key=lambda event: event.ts)
    rows = [(str(latest.core), f"{latest.status} · {latest.effort} · {latest.summary}")]
    if latest.error:
        rows.append(("", f"error: {latest.error}"))
    if latest.speech:
        rows.append(("", f"speech: {latest.speech}"))
    if latest.detail:
        rows.append(("", latest.detail))
    rows += [("", f"source: {source}") for source in latest.sources]
    return rows


def tick_rows(state: BrainState) -> list[tuple[str, str]]:
    """Returns the latest heartbeat ticks, the newest first."""
    return [
        (PlateView.clock(beat.ts),
         " · ".join(filter(None, [beat.outcome, beat.page or "no page", beat.summary])))
        for beat in reversed(state.beats[-SECTION_ROWS:])
    ]


def pass_rows(state: BrainState) -> list[tuple[str, str]]:
    """Returns the latest maintenance passes, the newest first."""
    return [
        (PlateView.clock(event.ts), f"{event.role} · {event.summary}")
        for event in reversed(state.passes[-SECTION_ROWS:])
    ]


def recalled_rows(state: BrainState) -> list[tuple[str, str]]:
    """Returns one row per memory id injected into the last turn."""
    return [(f"turn {state.turns}" if k == 0 else "", memory_id)
            for k, memory_id in enumerate(state.recalled[:SECTION_ROWS])]


def trace_rows(state: BrainState) -> list[tuple[str, str]]:
    """Returns the last trace: its claim, then one row per source line."""
    if state.trace_claim is None:
        return []
    return [("trace", state.trace_claim), *(("", line) for line in state.trace)]
