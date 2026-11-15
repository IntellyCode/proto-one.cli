from pydantic import BaseModel, PositiveFloat, PositiveInt


class ShowConfig(BaseModel):
    """The floating panel workers show things in, and the artifacts the owner keeps.

    `width` and `height` are a new panel's size in points; the owner resizes it and a reopened
    panel keeps its frame. `start_s` is the time the panel helper has to start and report ready,
    and `ack_s` the time one command has for its answer; a helper past either is restarted.
    `max_bytes` bounds one shown file and one file an artifact keeps; `artifact_chars` bounds the
    text `open_artifact` returns. `artifact_files` and `artifact_bytes` bound one artifact's count
    of files and their total size.
    """

    width: PositiveInt
    height: PositiveInt
    start_s: PositiveFloat
    ack_s: PositiveFloat
    max_bytes: PositiveInt
    artifact_chars: PositiveInt
    artifact_files: PositiveInt
    artifact_bytes: PositiveInt
