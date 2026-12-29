from jarvis.contracts.records.sdk_run_record import SdkRunRecord


class FakeRunSink:
    """In-memory `RunSink`: keeps every recorded run."""

    def __init__(self):
        self.runs: list[SdkRunRecord] = []

    async def record(self, run: SdkRunRecord) -> None:
        """Appends `run` to `runs`."""
        self.runs.append(run)
