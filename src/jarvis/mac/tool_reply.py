"""The reply and parameters the Mac tool sets share.

`Count` and `Limit`, and `LIMIT` as a schema, are the count parameters of listing tools.
"""

from typing import Annotated

from pydantic import Field

from jarvis.tools import SHOWN

ALREADY = "You already said so; the reply ends here unless more was asked."
LIMIT = {
    "type": "integer",
    "minimum": 1,
    "maximum": 200,
    "default": 50,
    "description": "How many to list, at most 200; 50 by default.",
}
Count = Annotated[
    int,
    Field(
        ge=1,
        le=200,
        description="How many to list, at most 200; 20 by default.",
        json_schema_extra=SHOWN,
    ),
]
Limit = Annotated[
    int, Field(ge=1, le=200, description=LIMIT["description"], json_schema_extra=SHOWN)
]
