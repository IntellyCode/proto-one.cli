from typing import Any, Self

from pydantic import BaseModel, ConfigDict, ModelWrapValidatorHandler, PrivateAttr, model_validator

from jarvis.contracts import Memory


class RuleAttrs(BaseModel):
    """The attributes of one lessons rule or observation, as stored in `Memory.attrs`.

    Each field reads one stored key; a key the memory lacks reads as the field's default. Keys
    outside the fields stay as extra attributes. `stored` returns the keys that were given, in the
    order they were given, followed by the fields assigned later in field order.
    """

    model_config = ConfigDict(extra="allow")

    stage: str | None = None
    explicit: bool | None = None
    about: str | None = None
    scope_tags: list[str] | None = None
    version: int | None = None
    quote: str | None = None
    turn_id: str | None = None
    polarity: str | None = None
    what_went_wrong: str | None = None
    error_class: str | None = None
    rule_reason: str | None = None
    examples: list[str] | None = None
    observation_ids: list[str] | None = None
    explicit_support: int = 0
    inferred_support: int = 0
    n_sessions: int = 0
    first_seen_ts: float | None = None
    last_support_ts: float | None = None
    times_applied: int = 0
    times_violated: int = 0
    last_violated_ts: float | None = None
    helpful: int = 0
    harmful: int = 0
    contradictions_open: int = 0
    retired_reason: str | None = None
    worded_version: int | None = None
    principle_id: str | None = None
    relation: str | None = None
    conversation_id: str | None = None
    forgotten: dict[str, Any] | None = None

    _keys: list[str] = PrivateAttr(default_factory=list)

    @model_validator(mode="wrap")
    @classmethod
    def _given_order(
        cls, data: dict[str, Any], handler: ModelWrapValidatorHandler[Self]
    ) -> Self:
        attrs = handler(data)
        attrs._keys = list(data)
        return attrs

    @classmethod
    def of(cls, memory: Memory) -> Self:
        """Returns the attributes of `memory`."""
        return cls.model_validate(memory.attrs)

    def stored(self) -> dict[str, Any]:
        """Returns the attributes as `Memory.attrs` holds them: every given key, in given order."""
        given = self.model_dump(exclude_unset=True)
        later = [key for key in given if key not in self._keys]
        return {key: given[key] for key in [*self._keys, *later]}

    @property
    def about_text(self) -> str:
        """The rule's subject, `content` when it has none."""
        return self.about or "content"

    @property
    def scope_text(self) -> str:
        """The rule's scope tags joined by commas, `global` when it has none."""
        return ", ".join(self.scope_tags or []) or "global"
