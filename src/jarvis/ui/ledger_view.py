from rich.console import Group, RenderableType
from rich.text import Text

from jarvis.ui.brain_state import BrainState
from jarvis.ui.palette import BRASS, WARM
from jarvis.ui.plate_view import PlateView

RECENT = 10


class LedgerView(PlateView):
    """The ledger page.

    The spend of the day, the session's runs by role and model, and the most recent runs; every
    figure is a usage estimate against the subscription.
    """

    def draw(self, state: BrainState) -> RenderableType:
        """Returns the ledger page drawn from `state`."""
        total = sum(run.cost_usd or 0.0 for run in state.runs)
        return Group(
            self.heading("Ledger", "usage estimates against the subscription"),
            Text(),
            Text(f"${state.spent_today:.2f} today · ${total:.3f} over {len(state.runs)} runs "
                 "this session", style=WARM),
            Text(),
            self.heading("By role"),
            self.table(["role", "model", "runs", "usd"], role_rows(state), accent=3, color=BRASS),
            Text(),
            self.heading("Recent runs"),
            self.table(["time", "role", "model", "effort", "usd"], recent_rows(state), accent=4,
                       color=BRASS),
        )


def role_rows(state: BrainState) -> list[tuple[str, str, str, str]]:
    """Returns the session's run count and cost per role and model, the costliest first."""
    totals: dict[tuple[str, str], tuple[int, float]] = {}
    for run in state.runs:
        runs, usd = totals.get((run.role, run.model), (0, 0.0))
        totals[(run.role, run.model)] = (runs + 1, usd + (run.cost_usd or 0.0))
    ordered = sorted(totals.items(), key=lambda item: -item[1][1])
    return [(role, model, str(runs), f"{usd:.3f}") for (role, model), (runs, usd) in ordered]


def recent_rows(state: BrainState) -> list[tuple[str, str, str, str, str]]:
    """Returns the last `RECENT` runs, the latest first."""
    return [
        (PlateView.clock(run.finished_ts), run.role, run.model, run.effort,
         f"{run.cost_usd:.3f}" if run.cost_usd is not None else "—")
        for run in reversed(state.runs[-RECENT:])
    ]
