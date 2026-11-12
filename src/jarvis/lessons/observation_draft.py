from typing import Literal

from pydantic import BaseModel


class ObservationDraft(BaseModel):
    """One moment of a conversation that shows a preference of the owner or a mistake of Jarvis.

    `quote` holds the owner's verbatim words from turn `turn_id`. `general_rule_text` holds the
    rule, in one imperative sentence with a one-clause reason, when the owner states the
    observation explicitly as a general rule. `matches_rule_id` names the active rule the
    observation bears on, and `relation` says whether it `supports`, `contradicts` or reports a
    violation of that rule. `note_id` names the note the observation generalises. `target` is set
    on an observation that teaches System 2: `content` or `relevance` for a reaction to the
    thought `thought_id`, and `missed` for a correction of Jarvis in a stretch where System 2
    passed nothing.
    """

    kind: Literal["preference", "lesson"]
    quote: str
    turn_id: str
    scope_tags: list[str]
    polarity: Literal["like", "dislike", "rule", "correction"]
    explicit: bool
    about: Literal["style", "content", "fact", "process"]
    what_went_wrong: str | None = None
    error_class: str | None = None
    general_rule_text: str | None = None
    matches_rule_id: str | None = None
    relation: Literal["supports", "contradicts", "violates"] | None = None
    note_id: str | None = None
    thought_id: str | None = None
    target: Literal["content", "relevance", "missed"] | None = None
