import time

from rich.box import Box
from rich.console import Group
from rich.table import Table
from rich.text import Text
from textual.widgets import Static

from jarvis.contracts import MaintenanceFinished
from jarvis.ui.brain_state import BrainState
from jarvis.ui.palette import BG, BRASS, INK, INK_DIM, INK_FAINT, WARM
from jarvis.ui.plate_view import PlateView
from jarvis.ui.pulse_card import PulseCard
from jarvis.ui.status_line import phase

COLUMNS = 3
BAR = Box("    \n  ▎ \n    \n    \n    \n    \n    \n    \n")
TITLES = {
    "responder": "Mind",
    "reflect": "Reflection",
    "heartbeat": "Heartbeat",
    "sleep_agent": "Sleep",
    "sleep_light": "Light sleep",
    "lessons": "Lessons",
    "personality": "Character",
    "verifier": "Verifier",
    "escalation": "Escalation",
}
ABOUT = {
    "reflect": "Thinks quietly about what was said and done.",
    "heartbeat": "Reads a wiki page or a recent document in quiet moments.",
    "sleep_agent": "Turns conversations into memories.",
    "sleep_light": "Turns what Jarvis read into gists and learns your names and terms.",
    "lessons": "Distills lessons from past work.",
    "personality": "Keeps Jarvis's character steady.",
    "verifier": "Checks claims against their sources.",
    "escalation": "Hands deep questions to a stronger model.",
}
PASSES = ("sleep_agent", "sleep_light", "lessons", "personality")
LATE = ("verifier", "escalation")
TICKS = {
    "quiet": "Read a page and found nothing new.",
    "finding": "Found something worth raising.",
    "aborted": "Stopped a tick early.",
}
MIND = {
    "LOADING": "Starting up.",
    "CLOSING": "Closing down.",
    "SPEAKING": "Speaking to you.",
    "TYPING": "Writing a reply.",
    "THINKING": "Thinking about a reply.",
    "MUTED": "Microphone muted.",
    "HEARING": "Listening to you.",
    "HOLDING": "Waiting for you to go on.",
    "LISTENING": "Ready for what you say next.",
}
AT_WORK = frozenset({"SPEAKING", "TYPING", "THINKING", "HEARING", "HOLDING"})
SOURCE_MARK = " | from "


class PulsePanel(Static):
    """The pulse panel of the work page: one card per part of the system, three to a row.

    The cards are the mind (System 1), the reflection (System 2), the heartbeat, the sleep
    passes, the lessons, the character, the memory and the verifier and escalation passes once
    they run. Each card states what the part is doing and when it last ran, and its sentences
    wrap at the card's width. The memory card adds the latest trace: why Jarvis believes a claim
    and where that came from. `show` takes the cards from a `BrainState` and `fold` sets the
    folded form, one line per card with its title and last run; the widget changes only when
    the cards or the form changed.
    """

    DEFAULT_CSS = f"""
    PulsePanel {{ height: auto; background: {BG}; padding: 0 0 1 0; }}
    """

    def __init__(self, id: str | None = None) -> None:
        super().__init__(id=id)
        self._cards: list[PulseCard] = []
        self._folded = False
        self._drawn: tuple[list[PulseCard], bool] | None = None

    def show(self, state: BrainState) -> None:
        """Redraws the cards from `state`."""
        self._cards = pulse_cards(state)
        self._draw_cards()

    def fold(self, folded: bool) -> None:
        """Draws one line per card when `folded` is set and the full cards otherwise."""
        self._folded = folded
        self._draw_cards()

    def _draw_cards(self) -> None:
        if self._drawn == (self._cards, self._folded):
            return
        self._drawn = (list(self._cards), self._folded)
        grid = Table.grid(expand=True, padding=(0, 3, 0, 0))
        for _ in range(COLUMNS):
            grid.add_column(ratio=1)
        for start in range(0, len(self._cards), COLUMNS):
            row = [_draw(card, self._folded) for card in self._cards[start:start + COLUMNS]]
            grid.add_row(*row, *[""] * (COLUMNS - len(row)))
            if not self._folded:
                grid.add_row()
        self.update(Group(Text("Pulse", style=f"bold {WARM}"), grid))


def pulse_cards(state: BrainState) -> list[PulseCard]:
    """Returns the cards of the pulse panel for `state`."""
    model: dict[str, str] = {}
    ran: dict[str, float] = {}
    for run in state.runs:
        model[run.role] = run.model
        ran[run.role] = run.finished_ts
    passes = {event.role: event for event in state.passes}
    for role, event in passes.items():
        ran[role] = max(ran.get(role, 0.0), event.ts)
    cards = [_mind(state, model, ran), _reflection(model, ran), _heartbeat(state, model)]
    for role in PASSES:
        cards.append(_pass(role, model, ran, passes))
    cards.append(_memory(state))
    cards += [_pass(role, model, ran, passes) for role in LATE if role in ran]
    return cards


def _pass(role: str, model: dict[str, str], ran: dict[str, float],
          passes: dict[str, MaintenanceFinished]) -> PulseCard:
    event = passes.get(role)
    return PulseCard(title=TITLES[role], model=model.get(role, ""),
                     now=_flat(event.summary) if event else ABOUT[role], last=_ran(ran.get(role)))


def _mind(state: BrainState, model: dict[str, str], ran: dict[str, float]) -> PulseCard:
    word = phase(
        state.turn_state,
        state.playing,
        state.systems,
        muted=state.user_muted,
        hearing=state.speech_active,
        closing=state.closing,
        typing=state.typing,
    )
    return PulseCard(title=TITLES["responder"], model=model.get("responder", ""),
                     now=MIND[word], last=_ran(ran.get("responder")), active=word in AT_WORK)


def _reflection(model: dict[str, str], ran: dict[str, float]) -> PulseCard:
    return PulseCard(title=TITLES["reflect"], model=model.get("reflect", ""),
                     now=ABOUT["reflect"], last=_ran(ran.get("reflect")))


def _heartbeat(state: BrainState, model: dict[str, str]) -> PulseCard:
    if state.reading_paused:
        return PulseCard(title=TITLES["heartbeat"], model=model.get("heartbeat", ""),
                         now="Reading paused until you ask again.",
                         last=_ran(state.beats[-1].ts if state.beats else None))
    if not state.beats:
        return PulseCard(title=TITLES["heartbeat"], model=model.get("heartbeat", ""),
                         now=ABOUT["heartbeat"], last=_ran(None))
    beat = state.beats[-1]
    return PulseCard(title=TITLES["heartbeat"], model=model.get("heartbeat", ""),
                     now=_flat(beat.summary or "") or TICKS[beat.outcome], last=_ran(beat.ts))


def _memory(state: BrainState) -> PulseCard:
    count = len(state.recalled)
    now = ("Nothing recalled yet." if not count else
           f"Recalled {count} memor{'y' if count == 1 else 'ies'} for the last turn.")
    recalled = time.time() - (time.monotonic() - state.recall_ts) if state.recall_ts else 0.0
    why = ""
    if state.trace_claim is not None:
        claim = _flat(state.trace_claim).removesuffix(".")
        sources = "; ".join(_flat(line.rsplit(SOURCE_MARK, 1)[-1]) for line in state.trace)
        why = f"Why I believe {claim}: {sources or 'nothing found'}."
    return PulseCard(title="Memory", model="", now=now, why=why,
                     last=_ran(max(recalled, state.trace_ts) or None))


def _ran(ts: float | None) -> str:
    return "not run yet" if not ts else f"ran {PlateView.clock(ts)}"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _draw(card: PulseCard, folded: bool) -> Table:
    title = Text(no_wrap=True, overflow="ellipsis")
    title.append(card.title, style=f"bold {WARM}")
    if card.model and not folded:
        title.append("  " + card.model, style=INK_DIM)
    head = Table.grid(expand=True)
    head.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
    head.add_column(justify="right", no_wrap=True)
    head.add_row(title, Text(card.last, style=INK_DIM))
    parts = [head]
    if not folded:
        parts.append(Text(card.now, style=INK))
        if card.why:
            parts.append(Text(card.why, style=INK_DIM))
    bar = Table(box=BAR, show_edge=False, show_header=False, pad_edge=False,
                padding=(0, 0, 0, 1), expand=True, border_style=BRASS if card.active else INK_FAINT)
    bar.add_column(width=0)
    bar.add_column(ratio=1)
    bar.add_row("", Group(*parts))
    return bar
