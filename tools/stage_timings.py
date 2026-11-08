from pydantic import BaseModel

STAGES = ("submit", "floor", "first", "stream")


class StageTimings(BaseModel):
    """The four stages of one turn in milliseconds, and the stage that took longest.

    `submit` runs from the line written to the terminal to the user turn written; `floor` from
    the commit to the bridge line; `first` from the bridge line to the first spoken answer text;
    `stream` from the first answer text to the end of the answer.
    """

    submit_ms: float | None
    floor_ms: float | None
    first_ms: float | None
    stream_ms: float | None
    total_ms: float | None
    slowest: str | None

    @classmethod
    def measure(
        cls,
        submit_ms: float | None,
        floor_ms: float | None,
        first_ms: float | None,
        stream_ms: float | None,
    ) -> "StageTimings":
        """Builds the record and names the longest stage, skipping stages the run lacks."""
        stages = {
            "submit": submit_ms,
            "floor": floor_ms,
            "first": first_ms,
            "stream": stream_ms,
        }
        known = {name: value for name, value in stages.items() if value is not None}
        slowest = max(known, key=known.__getitem__) if known else None
        total = sum(known.values()) if len(known) == len(STAGES) else None
        return cls(
            submit_ms=submit_ms,
            floor_ms=floor_ms,
            first_ms=first_ms,
            stream_ms=stream_ms,
            total_ms=total,
            slowest=slowest,
        )
