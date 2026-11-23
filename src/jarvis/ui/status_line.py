from jarvis.contracts import HumanState, SystemStatus, TurnState, TurnView, WorkerTaskRecord
from jarvis.contracts.literals import SPEAKING_STATES as REPLYING
from jarvis.ui.palette import BRASS, INK_DIM, STEEL, WARM

GATE = ("mind", "microphone")
HOLDING_STATES = frozenset({"user_paused", "user_thinking"})
PENDING = frozenset({"waiting", "loading"})
ENDING = frozenset({"closing", "closed"})
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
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
WORD_LOOK = {
    "closing": ("⠋", BRASS),
    "speaking": ("▶", STEEL),
    "typing": ("▶", STEEL),
    "listening": ("●", WARM),
    "transcribing": ("▶", WARM),
    "quiet": ("○", INK_DIM),
    "thinking": ("⠋", BRASS),
    "working": ("◆", BRASS),
    "idle": ("○", INK_DIM),
}
WORD_ANIMATED = frozenset({"closing", "thinking"})
LISTENING_STATES = frozenset({"user_speaking", "user_paused", "user_thinking"})


def phase(
    turn_state: TurnState,
    playing: bool,
    systems: dict[str, SystemStatus],
    *,
    muted: bool = False,
    hearing: bool = False,
    closing: bool = False,
    typing: bool = False,
    provisional: bool = False,
) -> str:
    """Returns the status word: one of the keys of `LOOK`.

    CLOSING holds while a system closes or `closing` is set, LOADING while the mind or the
    microphone is waiting or loading, then SPEAKING while `playing` (TYPING when `typing` marks
    the reply as text), THINKING while the reply runs without audio, MUTED, HEARING while the owner
    speaks (`turn_state` user_speaking or `hearing`), THINKING during a pause while a reply runs on
    a provisional turn (`provisional`), HOLDING during his other pauses and LISTENING in every
    other state.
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
    if provisional and turn_state == "user_paused":
        return "THINKING"
    if turn_state in HOLDING_STATES:
        return "HOLDING"
    return "LISTENING"


def slots(
    turn_state: TurnState,
    playing: bool,
    *,
    muted: bool,
    hearing: bool,
    closing: bool,
    typing: bool,
    generating: bool,
    working: bool,
    transcribing: bool,
) -> tuple[str, str, str]:
    """Returns the words of the three slots, each a key of `WORD_LOOK` or empty.

    Slot 1 is the audio channel: `closing` at shutdown, `typing` while a written reply is
    written, `speaking` while audio plays, `transcribing` while transcription mode is on,
    `listening` while the owner speaks or pauses (`turn_state` or `hearing`) and `quiet`
    otherwise, a muted microphone included. Slot 2 is
    `thinking` while System 1 generates (`generating`) and nothing plays. Slot 3 is `working`
    while a tool or a worker runs (`working`). Three empty slots read `idle` in slot 1, a muted
    microphone excepted.
    """
    if closing:
        audio = "closing"
    elif playing:
        audio = "typing" if typing else "speaking"
    elif transcribing:
        audio = "transcribing"
    elif hearing or turn_state in LISTENING_STATES:
        audio = "listening"
    else:
        audio = "quiet"
    mind = "thinking" if generating and not playing else ""
    hands = "working" if working else ""
    if audio == "quiet" and not mind and not hands and not muted:
        audio = "idle"
    return audio, mind, hands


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
    """The one-line live status: the slot words, presence and running tasks.

    The slot words are those of `slots`; `thinking` follows the turn state's replying states and
    `working` follows the running tasks.
    """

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
            view: The turn controller's view.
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
        state = _state(view, playing, systems, bool(running))
        return " | ".join([state, *presence, f"tasks: {tasks or 'none'}"])


def _state(
    view: TurnView, playing: bool, systems: dict[str, SystemStatus], working: bool
) -> str:
    closing = any(s.status in ENDING for s in systems.values())
    if loading(systems) and not closing:
        return f"{LOOK['LOADING'][0]} LOADING {tally(systems)}"
    words = slots(
        view.state,
        playing,
        muted=False,
        hearing=False,
        closing=closing,
        typing=False,
        generating=view.state in REPLYING,
        working=working,
        transcribing=False,
    )
    parts = [f"{WORD_LOOK[word][0]} {word}" for word in words if word]
    if closing:
        parts[0] += f" {tally(systems)}"
    return " · ".join(parts)


def _presence(human: HumanState) -> str:
    if not human.present:
        return "absent"
    return f"present, {human.attention or 'gaze unknown'}, {human.activity.replace('_', ' ')}"
