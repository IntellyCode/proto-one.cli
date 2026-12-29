from jarvis.contracts import SignalLine
from jarvis.interpretation.run_outcome import RunOutcome
from jarvis.interpretation.run_progress import RunProgress
from jarvis.notes import Essay, Essays
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.time_sense import TimeSense
from jarvis.signals.signal_renderer import SignalRenderer


class RunReport:
    """The words that tell System 1 about a run: how it ended and where it stands.

    `text` gives the `[Status]` lines of a run's end. The first line says who started the run and
    when it ended. Lines follow for how many essays were written, what went wrong or why nothing
    came of it, and one for each essay written, with whether it is new or rewritten, its title,
    its name, when it was written, whether something is still the owner's to say and its summary.
    `progress`, `stopped` and `idle` are answers of System 1's tools.

    Args:
        essays: The essays.
        owner: The owner's name.
        time: The time sense, which names the local times.
    """

    def __init__(self, essays: Essays, owner: OwnerName, time: TimeSense):
        self._essays = essays
        self._owner = owner
        self._time = time

    def text(self, outcome: RunOutcome | None, asked: bool, ended: float) -> str:
        """Returns the report of the run that ended at `ended`, in epoch seconds.

        Args:
            outcome: What the run did, None when it failed as a whole.
            asked: Whether the owner asked for the run.
            ended: The end of the run.
        """
        lines = [f"The thinking {self._origin(asked)} ended {self._moment(ended)}."]
        lines += ["It failed before it finished."] if outcome is None else self._outcome(outcome)
        return SignalRenderer().render(
            [SignalLine(tag="Status", label=None, text=line) for line in lines]
        )

    def progress(self, progress: RunProgress, asked: bool, since: float) -> str:
        """Returns where the run under way stands.

        Args:
            progress: Where its subjects stand.
            asked: Whether the owner started the run.
            since: The start of the run, in epoch seconds.
        """
        lines = [f"The thinking {self._origin(asked)} is under way since {self._moment(since)}."]
        if progress.finding:
            lines.append("Subjects are still being looked for.")
        lines += self._named("Written", progress.written)
        lines += self._named("Being thought through", progress.working)
        lines += self._named("Waiting", progress.waiting)
        lines += self._named("Ended with no essay", progress.missing)
        return " ".join(lines)

    def stopped(self, progress: RunProgress) -> str:
        """Returns what a stopped run wrote and what it left.

        Args:
            progress: Where its subjects stood when it had stopped.
        """
        lines = ["Your thinking is stopped."]
        lines += self._named("Written", progress.written) or ["Nothing was written."]
        left = [*progress.working, *progress.waiting, *progress.missing]
        if left:
            lines += self._named("Left without an essay, kept for the next run", left)
        if progress.finding:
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

    def _origin(self, asked: bool) -> str:
        return f"that {self._owner.label} asked for" if asked else "of the night"

    def _moment(self, ts: float) -> str:
        return f"{self._time.local(ts):%A %H:%M}"

    def _named(self, kind: str, names: list[str]) -> list[str]:
        return [f"{kind}: {', '.join(names)}."] if names else []

    def _outcome(self, outcome: RunOutcome) -> list[str]:
        essays = [
            (essay, name in outcome.rewritten)
            for name in outcome.written
            if (essay := self._essays.find(name)) is not None
        ]
        lines = []
        if essays:
            rewritten = sum(again for _, again in essays)
            lines.append(
                f"Essays written: {len(essays)}, of them {len(essays) - rewritten} new and "
                f"{rewritten} rewritten."
            )
        if outcome.usage_stopped:
            lines.append("Claude usage ran out, so it stopped early.")
        if outcome.search_failed:
            lines.append("The search for subjects failed, so some may be missing.")
        if outcome.failed:
            lines.append(f"These subjects got no essay: {', '.join(outcome.failed)}.")
        if outcome.skipped:
            lines.append("Nothing was said since the time before, so nothing was written.")
        lines += [self._essay(essay, "Rewritten" if again else "New") for essay, again in essays]
        if not lines:
            lines.append(
                "The subjects it took up were closed meanwhile."
                if outcome.subjects
                else "It found nothing to write an essay on."
            )
        return lines

    def _essay(self, essay: Essay, kind: str) -> str:
        waiting = (
            f"something is still {self._owner.label}'s to say"
            if essay.folder == "open"
            else "all is said"
        )
        return (
            f"{kind} essay '{essay.title}' (name {essay.name}, written "
            f"{essay.written:%Y-%m-%d %H:%M}, {waiting}): {' '.join(essay.summary.split())}"
        )
