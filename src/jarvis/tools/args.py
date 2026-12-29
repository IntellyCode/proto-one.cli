import json
from typing import Any, Self

from pydantic import BaseModel, ValidationError

SHOWN = {"shown_default": True}
"""The `json_schema_extra` of a field whose default the served schema carries."""


class Args(BaseModel):
    """The arguments of one tool, one field each.

    A field states its meaning and limits once: `Field(description=..., ge=..., le=...)`. A field
    with a default may be left out, and `model_fields_set` names the fields the call gave.
    `x: str = None` takes no null; `x: str | None = None` takes null too. A field named like a
    Python keyword takes an `alias`. The fields are read as JSON types, strictly, and unknown
    ones are dropped; an integer field takes a whole number such as 5.0. A `ValueError` raised
    by a validator reaches the model as its sentence.
    """

    @classmethod
    def served_schema(cls) -> dict[str, Any]:
        """Returns the JSON schema the model reads: nested models inlined, null as a type."""
        schema = cls.model_json_schema()
        served = _inline(schema, schema.get("$defs", {}))
        served.pop("description", None)
        return served

    @classmethod
    def read(cls, given: dict[str, Any]) -> Self:
        """Returns the arguments of one call.

        Args:
            given: The arguments as the client sent them.

        Raises:
            ValueError: A field is missing or wrong; the message is one sentence naming it.
        """
        try:
            # Strict pydantic reads 5.0 as no integer; JSON Schema reads it as one.
            whole = json.loads(json.dumps(given), parse_float=_number)
            return cls.model_validate_json(json.dumps(whole), strict=True)
        except ValidationError as error:
            raise ValueError(_sentence(error)) from error


def _number(literal: str) -> int | float:
    number = float(literal)
    return int(number) if number.is_integer() else number


def _inline(node: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    if "$ref" in node:
        target = defs[node["$ref"].rsplit("/", 1)[1]]
        node = {**target, **{key: value for key, value in node.items() if key != "$ref"}}
    options = node.get("anyOf", [])
    if {"type": "null"} in options:
        (option,) = [item for item in options if item != {"type": "null"}]
        inner = _inline(option, defs)
        outer = {key: value for key, value in node.items() if key != "anyOf"}
        node = {**inner, **outer, "type": [inner["type"], "null"]}
    shown = node.get("shown_default", False)
    served = {}
    for key, value in node.items():
        if key in ("title", "$defs", "shown_default") or (key == "default" and not shown):
            continue
        if key == "properties":
            value = {name: _inline(item, defs) for name, item in value.items()}
        elif key == "items":
            value = _inline(value, defs)
        elif key == "anyOf":
            value = [_inline(item, defs) for item in value]
        served[key] = value
    return served


def _sentence(error: ValidationError) -> str:
    first = error.errors()[0]
    # A union adds the name of the branch tried to the location.
    path = [str(part) for part in first["loc"] if part != "str" and "[" not in str(part)]
    name = ".".join(path)
    if first["type"] == "missing":
        return f"`{name}` is missing."
    message = first["msg"].removeprefix("Value error, ")
    if not name:
        return message
    return f"`{name}`: {message[0].lower()}{message[1:]}."
