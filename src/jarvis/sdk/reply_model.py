from typing import Any

from pydantic import BaseModel, model_validator


class ReplyModel(BaseModel):
    """A pydantic model of a model's JSON reply, where an explicit null means the field's default.

    A field that declares a default takes it when the reply writes null; a required field written
    null fails validation.
    """

    @model_validator(mode="before")
    @classmethod
    def _null_is_default(cls, data: Any) -> Any:
        """Drops every null whose field declares a default."""
        if not isinstance(data, dict):
            return data
        fields = cls.model_fields
        return {
            key: value
            for key, value in data.items()
            if value is not None or key not in fields or fields[key].is_required()
        }
