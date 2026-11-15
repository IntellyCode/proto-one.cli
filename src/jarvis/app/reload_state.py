from pydantic import BaseModel

from jarvis.contracts import HandoverState, PeopleState, TaskRequest


class ReloadState(BaseModel):
    """The live state a reload carries into the next process.

    `conversation_id`, `started_ts` and `last_ts` identify the open conversation, with
    `conversation_id` None when none is open. `mind` and `reflection` are the carried histories
    of the responder and the reflective self, the latter with its queued thoughts, `muted` is the
    microphone gate, `people` holds the voice tracks, temporary guests and people present,
    `tasks` are the requests of the queued and running tasks with `cores` their numbers,
    `companions` holds the rolling state of every living persistent task by task id, and `typed`
    is the typed-mode flag.
    """

    saved_ts: float
    conversation_id: str | None
    started_ts: float
    last_ts: float
    mind: HandoverState
    reflection: HandoverState
    muted: bool
    people: PeopleState
    tasks: list[TaskRequest]
    cores: dict[str, int]
    companions: dict[str, HandoverState] = {}
    typed: bool = False
