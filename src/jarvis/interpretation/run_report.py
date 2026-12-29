from jarvis.contracts import SignalLine
from jarvis.interpretation.run_outcome import RunOutcome
from jarvis.notes import Essay, Essays
from jarvis.personality.owner_name import OwnerName
from jarvis.personality.time_sense import TimeSense
from jarvis.signals.signal_renderer import SignalRenderer


class RunReport:
    """The `[Status]` lines that tell System 1 how a run ended.

    The first line says who started the run and when it ended. Lines follow for what went wrong
    or why nothing came of it, and one for each essay written, with whether it is new or
    rewritten, its title, its name, when it was written, whether something is still the owner's to
    say and its summary.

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
        owner = self._owner.label
        start = f"that {owner} asked for" if asked else "of the night"
        lines = [f"The thinking {start} ended {self._time.local(ended):%A %H:%M}."]
        lines += ["It failed before it finished."] if outcome is None else self._outcome(outcome)
        return SignalRenderer().render(
            [SignalLine(tag="Status", label=None, text=line) for line in lines]
        )

    def _outcome(self, outcome: RunOutcome) -> list[str]:
        lines = []
        if outcome.usage_stopped:
            lines.append("Claude usage ran out, so it stopped early.")
        if outcome.search_failed:
            lines.append("The search for subjects failed, so some may be missing.")
        if outcome.failed:
            lines.append(f"These subjects got no essay: {', '.join(outcome.failed)}.")
        if outcome.skipped:
            lines.append("Nothing was said since the time before, so nothing was written.")
        lines += [
            self._essay(essay, "Rewritten" if name in outcome.rewritten else "New")
            for name in outcome.written
            if (essay := self._essays.find(name)) is not None
        ]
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
