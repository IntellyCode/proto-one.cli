from jarvis.contracts import HumanState, SystemStatus, TurnState, TurnView, WorkerTaskRecord
from jarvis.contracts.literals import SPEAKING_STATES as REPLYING
from jarvis.ui.palette import BRASS, INK_DIM, STEEL, WARM

GATE = ("mind", "microphone")
HOLDING_STATES = frozenset({"user_paused", "user_thinking"})
PENDING = frozenset({"waiting", "loading"})
ENDING = frozenset({"closing", "closed"})
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
ANIMATED = frozenset({"LOADING", "THINKING", "CLOSING"})
LOOK = {
    "LOADING": ("⠋", BRASS),
    "LISTENING": ("●", WARM),
    "HEARING": ("●", f"bold {WARM}"),
    "HOLDING": ("◐", f"dim {WARM}"),
    "THINKING": ("⠋", BRASS),
    "SPEAKING": ("▶", STEEL),
    "TYPING": ("▶", STEEL),
    "MUTED": ("○", INK_DIM),
    "CLOSING": ("⠋", BRASS),
}


def phase(
    turn_state: TurnState,
    playing: bool,
    systems: dict[str, SystemStatus],
    *,
    muted: bool = False,
    hearing: bool = False,
    closing: bool = False,
    typing: bool = False,
) -> str:
    """Returns the status word: one of the keys of `LOOK`.

    CLOSING holds while a system closes or `closing` is set, LOADING while the mind or the
    microphone is waiting or loading, then SPEAKING while `playing` (TYPING when `typing` marks
    the reply as text), THINKING while the reply runs without audio, MUTED, HEARING while Denis
    speaks (`turn_state` user_speaking or `hearing`), HOLDING during his pauses and LISTENING in
    every other state.
    """
    if closing or any(s.status in ENDING for s in systems.values()):
        return "CLOSING"
    if loading(systems):
        return "LOADING"
    if playing:
        return "TYPING" if typing else "SPEAKING"
    if turn_state in REPLYING:
        return "THINKING"
    if muted:
        return "MUTED"
    if hearing or turn_state == "user_speaking":
        return "HEARING"
    if turn_state in HOLDING_STATES:
        return "HOLDING"
    return "LISTENING"


def loading(systems: dict[str, SystemStatus]) -> bool:
    """Returns whether the mind or the declared microphone is waiting or loading."""
    return any(systems[name].status in PENDING for name in GATE if name in systems)


def tally(systems: dict[str, SystemStatus]) -> str:
    """Returns `n/N`: the systems that reported out of all, or the closed ones while one closes."""
    if any(s.status in ENDING for s in systems.values()):
        count = sum(s.status in ("closed", "failed") for s in systems.values())
    else:
        count = sum(s.status not in PENDING for s in systems.values())
    return f"{count}/{len(systems)}"


class StatusLine:
    """The one-line live status: state word, presence and running tasks."""

    def render(
        self,
        view: TurnView,
        human: HumanState | None,
        running: list[WorkerTaskRecord],
        playing: bool,
        systems: dict[str, SystemStatus],
    ) -> str:
        """Returns the status line.

        Args:
            view: The turn controller's view; its `p_end` follows the state word when set.
            human: The latest human state; None leaves the presence segment out.
            running: The queued and running worker tasks.
            playing: Whether audio reaches the device.
            systems: The latest status of every registered system.

        Returns:
            The parts joined by ` | `.
        """
        tasks = ", ".join(
            f"{task.core} {task.effort} {task.status}" for task in running
        )
        presence = [] if human is None else [_presence(human)]
        return " | ".join([_state(view, playing, systems), *presence, f"tasks: {tasks or 'none'}"])


def _state(view: TurnView, playing: bool, systems: dict[str, SystemStatus]) -> str:
    word = phase(view.state, playing, systems)
    glyph = LOOK[word][0]
    text = f"{glyph} {word}"
    if word in ("LOADING", "CLOSING"):
        text += f" {tally(systems)}"
    return text if view.p_end is None else f"{text} (p={view.p_end:.2f})"


def _presence(human: HumanState) -> str:
    if not human.present:
        return "absent"
    return f"present, {human.attention or 'gaze unknown'}, {human.activity.replace('_', ' ')}"
