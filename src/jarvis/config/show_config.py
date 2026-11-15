from pydantic import BaseModel, Field, PositiveFloat, PositiveInt


class ShowConfig(BaseModel):
    """The floating panel workers show things in, and the artifacts the owner keeps.

    A new panel covers `area` of its screen's visible area. A picture keeps its own aspect
    ratio; a page takes `aspect`, written as width to height such as `16:9`. The panel's content
    scales with the window as the owner resizes it, and a reopened panel keeps its frame.
    `start_s` is the time the panel helper has to start and report ready, and `ack_s` the time
    one command has for its answer; a helper past either is restarted. `max_bytes` bounds one
    shown file and one file an artifact keeps; `artifact_chars` bounds the text `open_artifact`
    returns. `artifact_files` and `artifact_bytes` bound one artifact's count of files and their
    total size.
    """

    aspect: str = Field(pattern=r"^[1-9][0-9]*:[1-9][0-9]*$")
    area: float = Field(gt=0.0, le=0.64)
    start_s: PositiveFloat
    ack_s: PositiveFloat
    max_bytes: PositiveInt
    artifact_chars: PositiveInt
    artifact_files: PositiveInt
    artifact_bytes: PositiveInt

    @property
    def ratio(self) -> float:
        """Returns `aspect` as width over height."""
        width, height = self.aspect.split(":")
        return int(width) / int(height)
