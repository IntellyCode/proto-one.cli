from jarvis.contracts import SignalLine
from jarvis.interpretation.run_state import RunState
from jarvis.notes import Interpretation, Interpretations
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.time_sense import TimeSense
from jarvis.signals.signal_renderer import SignalRenderer


class RunReport:
    """The words that tell System 1 about a run: how it ended and where it stands.

    `text` gives the `[Status]` lines of a run's end. The first line says who started the run and
    when it ended. Lines follow for how many interpretations were written, what went wrong or why
    nothing
    came of it, and one for each interpretation written, with whether it is new or rewritten, its
    title,
    its name, when it was written, whether something is still the owner's to say and its summary.
    `progress`, `stopped` and `idle` are answers of System 1's tools.

    Args:
        interpretations: The interpretations.
        owner: The owner's name.
        time: The time sense, which names the local times.
    """

    def __init__(self, interpretations: Interpretations, owner: OwnerName, time: TimeSense):
        self._interpretations = interpretations
        self._owner = owner
        self._time = time

    def text(self, outcome: RunState | None, by_owner: bool, ended: float) -> str:
        """Returns the report of the run that ended at `ended`, in epoch seconds.

        Args:
            outcome: What the run did, None when it failed as a whole.
            by_owner: Whether the owner started the run.
            ended: The end of the run.
        """
        lines = [f"The thinking {self._origin(by_owner)} ended {self._moment(ended)}."]
        lines += ["It failed before it finished."] if outcome is None else self._outcome(outcome)
        return SignalRenderer().render(
            [SignalLine(tag="Status", label=None, text=line) for line in lines]
        )

    def progress(self, state: RunState, by_owner: bool, since: float) -> str:
        """Returns where the run under way stands.

        Args:
            state: Where the run stands.
            by_owner: Whether the owner started the run.
            since: The start of the run, in epoch seconds.
        """
        lines = [f"The thinking {self._origin(by_owner)} is under way since {self._moment(since)}."]
        if state.finding:
            lines.append("Subjects are still being looked for.")
        lines += self._named("Written", state.written)
        lines += self._named("Being thought through", state.named("working"))
        lines += self._named("Waiting", state.named("waiting"))
        lines += self._named("Ended with no interpretation", state.named("failed"))
        return " ".join(lines)

    def stopped(self, state: RunState) -> str:
        """Returns what a stopped run wrote and what it left.

        Args:
            state: Where the run stood when it had stopped.
        """
        lines = ["Your thinking is stopped."]
        lines += self._named("Written", state.written) or ["Nothing was written."]
        left = [*state.named("waiting"), *state.named("failed")]
        if left:
            lines += self._named("Left without an interpretation, kept for the next run", left)
        if state.finding:
            lines.append("Subjects were still being looked for.")
        return " ".join(lines)

    def idle(self, ended: float | None) -> str:
        """Returns that no run is under way, and when the last one ended.

        Args:
            ended: The end of the last run since Jarvis started, in epoch seconds, None before one.
        """
        last = (
            "None has ended since you were started."
            if ended is None
            else f"The last run ended {self._moment(ended)}."
        )
        return f"Your thinking is not under way. {last}"

    def _origin(self, by_owner: bool) -> str:
        return f"that {self._owner.label} asked for" if by_owner else "of the night"

    def _moment(self, ts: float) -> str:
        return f"{self._time.local(ts):%A %H:%M}"

    def _named(self, kind: str, names: list[str]) -> list[str]:
        return [f"{kind}: {', '.join(names)}."] if names else []

    def _outcome(self, outcome: RunState) -> list[str]:
        interpretations = [
            (interpretation, outcome.stands[name] == "rewritten")
            for name in outcome.written
            if (interpretation := self._interpretations.find(name)) is not None
        ]
        lines = []
        if interpretations:
            rewritten = sum(again for _, again in interpretations)
            lines.append(
                f"Interpretations written: {len(interpretations)}, of them "
                f"{len(interpretations) - rewritten} new and "
                f"{rewritten} rewritten."
            )
        if outcome.usage_stopped:
            lines.append("Claude usage ran out, so it stopped early.")
        if outcome.search_failed:
            lines.append("The search for subjects failed, so some may be missing.")
        if outcome.failed:
            lines.append(f"These subjects got no interpretation: {', '.join(outcome.failed)}.")
        if outcome.skipped:
            lines.append("Nothing was said since the time before, so nothing was written.")
        lines += [
            self._interpretation(interpretation, "Rewritten" if again else "New")
            for interpretation, again in interpretations
        ]
        if not lines:
            lines.append(
                "The subjects it took up were closed meanwhile."
                if outcome.subjects
                else "It found nothing to write an interpretation on."
            )
        return lines

    def _interpretation(self, interpretation: Interpretation, kind: str) -> str:
        waiting = (
            f"something is still {self._owner.label}'s to say"
            if interpretation.waits_for_owner
            else "all is said"
        )
        return (
            f"{kind} interpretation '{interpretation.title}' (name {interpretation.name}, "
            f"written {interpretation.written:%Y-%m-%d %H:%M}, {waiting}): "
            f"{' '.join(interpretation.summary.split())}"
        )
