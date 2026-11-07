from jarvis.contracts import HumanState, TurnView, WorkerTaskRecord


class StatusLine:
    """The one-line live status: turn state, presence, running tasks and today's spend."""

    def render(
        self,
        view: TurnView,
        human: HumanState | None,
        running: list[WorkerTaskRecord],
        spent_today: float,
    ) -> str:
        """Returns the status line.

        Args:
            view: The turn controller's view; its `p_end` follows the state when set.
            human: The latest human state; None leaves the presence segment out.
            running: The queued and running worker tasks.
            spent_today: The USD spent on Claude since local midnight.

        Returns:
            The parts joined by ` | `.
        """
        tasks = ", ".join(f"{task.task_id} {task.effort} {task.status}" for task in running)
        presence = [] if human is None else [_presence(human)]
        return " | ".join(
            [_state(view), *presence, f"tasks: {tasks or 'none'}", f"${spent_today:.2f} today"]
        )


def _state(view: TurnView) -> str:
    state = view.state.replace("_", " ")
    return state if view.p_end is None else f"{state} (p={view.p_end:.2f})"


def _presence(human: HumanState) -> str:
    if not human.present:
        return "absent"
    return f"present, {human.attention or 'gaze unknown'}, {human.activity.replace('_', ' ')}"
