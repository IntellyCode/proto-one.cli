from pydantic import BaseModel


class SdkStep(BaseModel):
    """One completed step of a session's transcript: a point a fork can resume at.

    `point` is the session id and message uuid that end the step. `tool_use_ids` lists, in order,
    the tool calls answered up to and including the step.
    """

    point: tuple[str, str]
    tool_use_ids: tuple[str, ...] = ()
