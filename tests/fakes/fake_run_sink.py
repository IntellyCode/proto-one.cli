from jarvis.contracts.literals import Role
from jarvis.contracts.records.sdk_run_record import SdkRunRecord


class FakeRunSink:
    """In-memory `RunSink`: keeps every recorded run and sums their cost per role."""

    def __init__(self):
        self.runs: list[SdkRunRecord] = []

    async def record(self, run: SdkRunRecord) -> None:
        """Appends `run` to `runs`."""
        self.runs.append(run)

    async def spent_today(self, role: Role) -> float:
        """Returns the summed cost of the recorded runs of `role`."""
        return sum(run.cost_usd or 0.0 for run in self.runs if run.role == role)
